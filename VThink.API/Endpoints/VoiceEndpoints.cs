using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Mvc;
using VThink.API.Database;
using VThink.API.Security;

namespace VThink.API.Endpoints;

/// <summary>
/// Teaching a voice and hearing voice messages. The person's number always comes from the
/// session, so nobody can reach another person's recordings.
/// </summary>
public static partial class VoiceEndpoints
{
    private const long LargestRecording = 9L * 1024 * 1024;

    private sealed record ConsentRequest(string? Consent);

    [GeneratedRegex(@"\A(rec|msg)_[0-9a-f]{12}\z")]
    private static partial Regex AudioId();

    public static void MapVoice(this IEndpointRouteBuilder app)
    {
        var voice = app.MapGroup("/api/voice").RequireAuthorization();

        voice.MapGet("", (EngineClient engine, HttpContext context) =>
            Forward(engine, context, HttpMethod.Get, ""));
        voice.MapPost("", (ConsentRequest request, EngineClient engine, HttpContext context) =>
            Forward(engine, context, HttpMethod.Post, "", JsonContent.Create(
                new { name = context.SignedInUser().DisplayName, consent = request.Consent ?? "" })));
        voice.MapDelete("", (EngineClient engine, HttpContext context) =>
            Forward(engine, context, HttpMethod.Delete, ""));

        voice.MapGet("/prompts", async (string? space, AuthDatabase database, EngineClient engine,
            HttpContext context) =>
        {
            // The sentences come from approved files, so the same access rule applies as for asking.
            if (!string.IsNullOrEmpty(space)
                && !await ChatEndpoints.MayUseAsync(database, context.SignedInUser(), space))
                return Problem.Of(ChatEndpoints.NoAccess, 403);
            return await Forward(engine, context, HttpMethod.Get, "/prompts"
                + (string.IsNullOrEmpty(space) ? "" : $"?space={Uri.EscapeDataString(space)}"));
        });

        voice.MapPost("/recordings", (EngineClient engine, HttpContext context) =>
            Forward(engine, context, HttpMethod.Post, "/recordings", EngineClient.BodyOf(context.Request)))
            .WithMetadata(new RequestSizeLimitAttribute(LargestRecording));
        voice.MapGet("/recordings/{id}", (string id, EngineClient engine, HttpContext context) =>
            ForwardAudio(engine, context, HttpMethod.Get, id, $"/recordings/{id}"));
        voice.MapPost("/recordings/{id}/confirm", (string id, EngineClient engine, HttpContext context) =>
            ForwardAudio(engine, context, HttpMethod.Post, id, $"/recordings/{id}/confirm"));
        voice.MapDelete("/recordings/{id}", (string id, EngineClient engine, HttpContext context) =>
            ForwardAudio(engine, context, HttpMethod.Delete, id, $"/recordings/{id}"));

        voice.MapGet("/messages/{id}", async (string id, EngineClient engine, HttpContext context) =>
        {
            if (!AudioId().IsMatch(id))
                return Problem.Of("Not found.", 404);
            await engine.ForwardAsync(context, HttpMethod.Get,
                $"voice/messages/{id}?userId={context.SignedInUser().Id}", null);
            return Results.Empty;
        });
    }

    private static Task<IResult> ForwardAudio(EngineClient engine, HttpContext context,
        HttpMethod method, string id, string path) => AudioId().IsMatch(id)
            ? Forward(engine, context, method, path)
            : Task.FromResult(Problem.Of("Not found.", 404));

    private static async Task<IResult> Forward(EngineClient engine, HttpContext context,
        HttpMethod method, string path, HttpContent? content = null)
    {
        await engine.ForwardAsync(context, method, $"voice/{context.SignedInUser().Id}{path}", content);
        return Results.Empty;
    }
}