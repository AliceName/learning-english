import Icon from "@/components/site-icon";
import styles from "./profile.module.css";

export default function ProfileHeading() {
  return <header className={styles.heading}>
    <Icon name="person" />
    <div>
      <h1>Hồ sơ cá nhân</h1>
      <p>Một chút về bạn, một mục tiêu cho hành trình phía trước.</p>
    </div>
    <span />
    <svg className={styles.book} viewBox="0 0 206 100" fill="none" aria-hidden="true">
      <path fill="currentColor" opacity=".7" d="M0 100a35 35 0 0 1 48-34 37 37 0 0 1 70 7c18-6 40-6 51 8a24 24 0 0 1 37 19Z" />
      <path fill="#ffc55c" d="M51 9q2 10 11 11-9 2-11 11-2-9-11-11 9-1 11-11Z" />
      <path fill="currentColor" d="M190 2q2 8 8 9-6 1-8 9-2-8-8-9 6-1 8-9ZM21 41q2 6 7 7-5 1-7 7-2-6-7-7 5-1 7-7Z" />
      <g transform="translate(70 13) skewX(-10)" stroke="var(--book-line)" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round">
        <path fill="currentColor" d="M0 17Q28 6 60 20q34-14 60-3l3 62q-31-9-63 4-29-13-63-4Z" />
        <path fill="white" d="M4 12Q30 1 60 16q29-15 56-4v60q-29-10-56 5-29-15-56-5Z" />
        <path fill="white" d="M8 6Q34-7 60 10 84-7 112 6v59q-25-11-52 6-27-17-52-6Z" />
        <path d="M60 10v61" />
        <path stroke="currentColor" d="M19 19q15-5 30 2M19 30q15-5 30 2M19 41q13-5 22-1M71 21q15-7 30-2M71 32q15-7 30-2M71 43q12-6 24-4" />
      </g>
    </svg>
  </header>;
}
