using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Mvc;

namespace QKeyAI.API.Endpoints;

/// <summary>Passes knowledge, sharing and model management to the engine, for administrators only.</summary>
public static partial class KnowledgeEndpoints
{
    private const long LargestUpload = 600L * 1024 * 1024;

    // Only plain names are passed on, so a path can never leave "knowledge/".
    [GeneratedRegex(@"\A[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\z")]
    private static partial Regex PlainPath();

    public static void MapKnowledge(this IEndpointRouteBuilder admin)
    {
        admin.MapMethods("/knowledge/{**path}", ["GET", "POST", "PUT", "DELETE"],
            async (string path, EngineClient engine, HttpContext context) =>
            {
                if (!PlainPath().IsMatch(path))
                    return Problem.Of("Not found.", 404);
                await engine.ForwardAsync(context, new HttpMethod(context.Request.Method),
                    $"knowledge/{path}", EngineClient.BodyOf(context.Request));
                return Results.Empty;
            }).WithMetadata(new RequestSizeLimitAttribute(LargestUpload));
        foreach (var area in new[] { "network", "models" })
            admin.MapMethods($"/{area}/{{**path}}", ["GET", "POST", "PUT", "DELETE"],
                async (string? path, EngineClient engine, HttpContext context) =>
                {
                    if (path is not null && !PlainPath().IsMatch(path))
                        return Problem.Of("Not found.", 404);
                    await engine.ForwardAsync(context, new HttpMethod(context.Request.Method),
                        path is null ? area : $"{area}/{path}", EngineClient.BodyOf(context.Request));
                    return Results.Empty;
                });
    }
}
