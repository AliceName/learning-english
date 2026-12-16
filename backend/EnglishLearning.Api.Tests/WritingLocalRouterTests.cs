using System.Net;
using System.Net.Http.Json;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Tests;

public sealed class WritingLocalRouterTests
{
    private sealed class Handler(Func<HttpRequestMessage,HttpResponseMessage> reply) : HttpMessageHandler
    {
        public int Calls { get; private set; }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken cancellationToken)
        { Calls++; return Task.FromResult(reply(request)); }
    }

    private static WritingAnalysisRouter Router(Handler apiHandler,Handler localHandler)
    {
        var config=new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string,string?>
            { ["WritingAi:Provider"]="local" }).Build();
        var options=Options.Create(new WritingApiOptions { Model="test",CallsPerDay=0 });
        var api=new WritingApiClient(new HttpClient(apiHandler),options,new WritingApiBudget(TimeProvider.System,options),
            TimeProvider.System,config,NullLogger<WritingApiClient>.Instance);
        var local=new WritingAiClient(new HttpClient(localHandler) { BaseAddress=new Uri("http://local-writing/") });
        return new WritingAnalysisRouter(api,local,config);
    }

    [Fact]
    public async Task Local_route_accepts_qwen_provenance_and_sixty_sentence_budget_without_calling_api()
    {
        const string text="Technology have changed the way we work.";
        const string corrected="Technology has changed the way we work.";
        var api=new Handler(_=>throw new Exception("External API must not be called"));
        var local=new Handler(request=>new HttpResponseMessage(HttpStatusCode.OK) { Content=JsonContent.Create(
            request.RequestUri!.AbsolutePath.EndsWith("capabilities")
            ? (object)new WritingCapabilities("ready",true,false,"disabled",512,2048,60,false)
            : request.RequestUri.AbsolutePath.EndsWith("preflight")
            ? new WritingPreflight(10,512,true,true,2048,60,[new(0,0,text.Length,90,"ready")])
            : new WritingAnalysis("B1",corrected,[new(text,corrected,SourceStart:0,SourceEnd:text.Length)],[],
                new(GecRun:"qwen-gec-dpo-extra-epoch-20261213-v1/checkpoint-18",GecAdapterSha256:new string('a',64),Provider:"local"),
                GecCoverage:new(1,1,0,0,0,0,0,60))) });
        var router=Router(api,local);
        Assert.Equal("local",router.Mode);
        Assert.Equal(60,(await router.CapabilitiesAsync(default)).GecSentenceLimit);
        Assert.True((await router.PreflightAsync(new() { OriginalText=text,Corrections=true },default)).CanAnalyze);
        var result=await router.AnalyzeAsync(new() { OriginalText=text,Corrections=true },default);
        Assert.Equal(corrected,result.CorrectedText);
        Assert.Equal("local",result.Provenance!.Provider);
        Assert.Equal(0,api.Calls);
        Assert.Equal(3,local.Calls);
    }

    [Fact]
    public async Task Local_failure_does_not_send_the_essay_to_an_external_provider()
    {
        var api=new Handler(_=>throw new Exception("No API fallback"));
        var router=Router(api,new Handler(_=>new HttpResponseMessage(HttpStatusCode.ServiceUnavailable)));
        await Assert.ThrowsAsync<WritingAiException>(()=>router.AnalyzeAsync(new() { OriginalText="I read books every day.",Corrections=true },default));
        Assert.Equal(0,api.Calls);
    }
}
