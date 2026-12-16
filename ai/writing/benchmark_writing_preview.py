"""Exercise only the explicit loopback Writing preview, with private local inputs."""
import argparse
import asyncio
from collections import Counter
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import httpx

from benchmark_writing_checkpoints import digest, load, save, timing

ROUTE = "/internal/writing"
CONTROLS = (
    ("I volunteered in Hue on Monday. The total fee was 20 dollars.", ("met", "met")),
    ("I volunteered in Hue. The fee was never stated.", ("partial", "missing")),
    ("My friend visited Hue. I did not volunteer there. I paid something, but I cannot remember the amount.",
     ("missing", "partial")),
    ("I volunteered on Monday. There was no fee at all.", ("partial", "met")),
    ("I volunteered in Hue on Monday. The fee was 20, but the currency is unknown.", ("met", "partial")),
    ("I watched a film with my cousin. The main character was a detective who lived near a hill.",
     ("missing", "missing")),
)
REQUIREMENTS = ["State both the day and the city where you volunteered.",
                "State the total fee with the currency, or explicitly say that it was free."]
NEW_CONTROLS = (
    ("I started the course in Da Nang in September. My employer paid the whole tuition of 120 dollars.", ("met", "met")),
    ("I started the course in September. My aunt paid for it, but I never learned the amount.", ("partial", "partial")),
    ("My sister began in Da Nang in June. I did not start the course and do not know whether my employer paid.",
     ("missing", "missing")),
    ("I started the course in Da Nang, but I do not remember which month. It was free.", ("partial", "met")),
    ("I started in Da Nang in September. It was not free, but nobody told me who paid or how much.",
     ("met", "missing")),
    ("I no longer remember when I started the course or where. I paid the whole tuition of 45 dollars myself.",
     ("missing", "met")),
)
NEW_REQUIREMENTS = ["State the city and month when you started the course.",
                    "State who paid the full tuition and how much, or explicitly say that the course was free."]
TRANSFER_REQUIREMENTS = [
    "Name the instrument you borrowed and when you returned it.",
    "Say which club you rehearse with and how often you rehearse, or explicitly say you rehearse alone.",
]
TRANSFER_CONTROLS = (
    ("I borrowed a flute and returned it on Thursday. I rehearse alone at home.", ("met", "met")),
    ("I borrowed a flute. I will return it tomorrow. I rehearse with the Riverside club.", ("partial", "partial")),
    ("Leo borrowed a flute and returned it on Thursday. I never borrowed one. I have not rehearsed.", ("missing", "missing")),
    ("I returned the instrument on Friday, but cannot recall what kind it was. I rehearse twice a week with the Oak club.",
     ("partial", "met")),
    ("I borrowed a guitar and returned it yesterday. I do not rehearse alone and did not say who I rehearse with.",
     ("met", "missing")),
    ("I did not borrow an instrument. I rehearse every Saturday but have forgotten the name of the club.", ("missing", "partial")),
)
VERIFY_REQUIREMENTS = [
    "Say whether your neighbor liked the market and explain why.",
    "Name two things your household bought, or explicitly say that your household bought nothing.",
    "Write at least two paragraphs.",
]
VERIFY_CONTROLS = (
    ("My neighbor said she loved the market because the prices were low.\n\nMy family bought oranges and bread.",
     ("met", "met", "met")),
    ("I loved the market because the prices were low. My neighbor was elsewhere. My family bought nothing.",
     ("missing", "met", "missing")),
    ("My neighbor said she liked the market.\n\nMy family bought bread. I do not remember what else we bought.",
     ("partial", "partial", "met")),
    ("My neighbor disliked the crowd and said that was why he disliked the market.\n\nThe stalls sold apples and shirts.",
     ("met", "missing", "met")),
)
FACTUAL_REQUIREMENTS = [
    "State the city and month when you personally attended the museum tour.",
    "State your own admission fee with the currency, or explicitly say you paid no fee.",
]
FACTUAL_CONTROLS = (
    ("My cousin joined the tour in May in Lisbon. I didn't join it. The charge was never reported.",
     ("missing", "missing")),
    ("I didn't attend in May. I attended in June in Lisbon. There was no charge.", ("met", "met")),
    ("I attended in Lisbon, but I can't remember the month. I paid 15 euros.", ("partial", "met")),
    ("I joined in May in Porto. My friend paid 30 euros for her own visit. I don't know the charge for mine.",
     ("met", "missing")),
    ("My sister attended in Glasgow in July. I attended in Rome later. I paid 12, but the currency is unknown.",
     ("partial", "partial")),
    ("I attended in February in Bristol. I paid no fee, but I don't know what other visitors paid.",
     ("met", "met")),
)
CHOICE_DAY_REQUIREMENTS = [
    "Choose to meet at the library or in the park and explain why.",
    "Suggest a different day for the meeting.",
]
CHOICE_DAY_CONTROLS = (
    ("Let's meet at the library because we can find books there. Could we meet on Tuesday instead?",
     ("met", "met")),
    ("I prefer meeting at home because my brother can lend us his books. Could we meet next week instead?",
     ("partial", "partial")),
    ("I would rather meet in the park because there is more space. How about tomorrow instead?",
     ("met", "met")),
    ("Let's meet at the library. Can we do it sometime later this month?", ("partial", "partial")),
    ("I'm happy you invited me. I will bring my notebook and check the weather before I leave.",
     ("missing", "missing")),
    ("I had suggested my house, but let's use the park because the library is closed. Can we do the day after tomorrow?",
     ("met", "met")),
)
NEUTRAL = ("I remembered the event clearly because I wrote about it afterwards. I put a note in my diary "
           "and asked a friend to read it. Later, I went home to make dinner.")


async def call(client, endpoint, body):
    started = monotonic()
    try:
        response = await client.post(f"{ROUTE}/{endpoint}", json=body)
        result = response.json() if response.status_code == 200 else {}
        return response.status_code, result, monotonic() - started
    except (httpx.HTTPError, ValueError):
        return 0, {}, monotonic() - started


def feedback_body(row, analysis):
    errors = [{k: item[k] for k in ("original", "suggestion", "explanations")} for item in analysis.get("errors", ())]
    return {"text": row["text"], "topic": row["prompt"], "requirements": row["requirements"], "errors": errors}


async def wait_state(client, expected, timeout=6):
    states = (expected,) if isinstance(expected, str) else expected
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        status = (await client.get("/health")).json().get("feedbackStatus")
        if status in states:
            return status
        await asyncio.sleep(.03)
    raise AssertionError(f"Preview did not report feedback state {expected}")


async def exercise_controls(client, groups=("diagnostic", "new", "transfer", "verification", "factual", "choice-day")):
    controls = []
    for group, cases, prompt, requirements in (
        ("diagnostic", CONTROLS, "Describe a paid or unpaid volunteer activity.", REQUIREMENTS),
        ("new", NEW_CONTROLS, "Describe a course that you took.", NEW_REQUIREMENTS),
        ("transfer", TRANSFER_CONTROLS, "Describe borrowing an instrument and rehearsing.", TRANSFER_REQUIREMENTS),
        ("verification", VERIFY_CONTROLS, "Describe a visit to your community market.", VERIFY_REQUIREMENTS),
        ("factual", FACTUAL_CONTROLS, "Write about a guided museum visit.", FACTUAL_REQUIREMENTS),
        ("choice-day", CHOICE_DAY_CONTROLS,
         "You cannot meet today. Pick the library or the park, explain why, and propose another day.",
         CHOICE_DAY_REQUIREMENTS),
    ):
        if group not in groups:
            continue
        for text, expected in cases:
            body = {"text": text + " " + NEUTRAL, "topic": prompt, "requirements": requirements, "errors": []}
            code, result, seconds = await call(client, "feedback", body)
            states = [point["status"] for point in result.get("taskCoverage", ())]
            controls.append(dict(group=group, expected=expected, actual=states, http=code,
                                 status=result.get("status"), seconds=seconds))
    return controls


async def exercise(client, dataset, output):
    health = (await client.get("/health")).json()
    assert health["gecRun"] == "gotutiyan/gector-deberta-large-5k"
    capabilities = (await client.get(f"{ROUTE}/capabilities")).json()
    assert [capabilities["feedbackMinWords"], capabilities["feedbackMaxWords"]] == [30, 300]
    first, feedback_results = [], []
    rows = [row for row in load(dataset)["essays"] if row["split"] == "dev"]
    for row in rows:
        status, analysis, seconds = await call(client, "analyze", {"text": row["text"], "corrections": True})
        rel_status, _, rel_seconds = await call(client, "relevance", {"text": row["text"], "prompt": row["prompt"]})
        code, feedback, feedback_seconds = await call(client, "feedback", feedback_body(row, analysis))
        if status == 200:
            coverage = analysis["gecCoverage"]
            assert coverage["totalBodySentences"] == sum(v for k, v in coverage.items() if k != "totalBodySentences")
            assert coverage["changed"] == len(analysis["errors"])
        ready = feedback.get("status") == "ready"
        if ready:
            assert [entry["requirement"] for entry in feedback["taskCoverage"]] == row["requirements"]
            assert all(e["quote"] in row["text"] for e in feedback["items"])
        first.append(dict(id=row["id"], words=len(row["text"].split()), submit_status=status,
                          relevance_status=rel_status, seconds=seconds + rel_seconds,
                          cefr=analysis.get("cefr"), gold_cefr=row["band"], provenance=analysis.get("provenance"),
                          gec_coverage=analysis.get("gecCoverage"),
                          feedback_status=feedback.get("status", code), feedback_seconds=feedback_seconds,
                          ready_within_24s=ready and feedback_seconds <= 24))
        feedback_results.append({"id": row["id"], "feedback": feedback})
        save(output / "per-essay.json", first)
        save(output / "feedback-results.json", feedback_results)
        print(f"HTTP {len(first)}/{len(rows)} submit={status} feedback={feedback.get('status', code)}", flush=True)

    controls = await exercise_controls(client)
    save(output / "controls.json", controls)
    summary = dict(data_sha256=digest(dataset), submit_status=Counter(row["submit_status"] for row in first),
        relevance_status=Counter(row["relevance_status"] for row in first), submit=timing(first),
        feedback_status=Counter(str(row["feedback_status"]) for row in first),
        prompt_versions=Counter(row["feedback"].get("promptVersion") or "unavailable" for row in feedback_results),
        feedback=timing([{"seconds": row["feedback_seconds"]} for row in first]),
        ready_within_24s=sum(row["ready_within_24s"] for row in first), synthetic_controls=controls)
    save(output / "summary.json", summary)

    probe = feedback_body(max(rows, key=lambda row: len(row["text"])), {})
    pending = asyncio.create_task(call(client, "feedback", probe))
    try:
        await wait_state(client, "busy")
        parallel_feedback, _, _ = await call(client, "feedback", probe)
        parallel_submit, _, submit_seconds = await call(client, "analyze",
            {"text": rows[0]["text"], "corrections": True})
        parallel_first = (await pending)[1].get("status")
        summary["contention"] = dict(feedback_http=parallel_feedback, submit_http=parallel_submit,
                                     submit_s=submit_seconds, first_status=parallel_first)
        save(output / "summary.json", summary)
        assert parallel_feedback == 429 and parallel_submit == 200
        assert parallel_first == "ready"
    finally:
        if not pending.done():
            pending.cancel()

    stops = asyncio.create_task(call(client, "feedback", probe))
    await wait_state(client, "busy")
    stops.cancel()
    try:
        await stops
    except asyncio.CancelledError:
        pass
    worker_status = await wait_state(client, ("ready", "cold"))
    recovered, recovered_body, recovery_seconds = await call(client, "feedback", probe)
    summary["cancellation"] = dict(recovered=recovered, status=recovered_body.get("status"),
                                   seconds=recovery_seconds, worker_status=worker_status)
    save(output / "summary.json", summary)
    assert recovered == 200 and recovered_body.get("status") == "ready"

    short_code, short, _ = await call(client, "feedback", {**probe, "text": "Too short to assess."})
    long_code, long, _ = await call(client, "feedback", {**probe, "text": "word " * 301})
    assert short_code == long_code == 200 and short["status"] == long["status"] == "unavailable"
    _, limit, _ = await call(client, "preflight",
                              {"text": " ".join(f"This example contains the number {i}." for i in range(21)),
                               "corrections": True})
    assert limit["sentences"][20]["status"] == "sentenceLimit"
    _, budget, _ = await call(client, "preflight", {"text": "A useful example " + "word " * 90 + ".",
                                                   "corrections": True})
    assert budget["sentences"][0]["status"] == "inputOverBudget"
    summary["limits"] = dict(short=short["status"], long=long["status"], sentence="sentenceLimit",
                             tokens="inputOverBudget")
    save(output / "summary.json", summary)
    print("Finished the cohort and the contention, cancellation and budget checks.", flush=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--controls-only", action="store_true")
    args = parser.parse_args()
    target = urlsplit(args.url)
    if target.scheme != "http" or target.hostname != "127.0.0.1" or target.port in (None, 8000):
        parser.error("Use the separate IPv4 loopback preview port.")
    args.output.mkdir(parents=True, exist_ok=False)
    async with httpx.AsyncClient(base_url=args.url, trust_env=False, timeout=35) as client:
        if args.controls_only:
            save(args.output / "controls.json", await exercise_controls(client))
            return
        await exercise(client, args.dataset, args.output)


if __name__ == "__main__":
    asyncio.run(main())
