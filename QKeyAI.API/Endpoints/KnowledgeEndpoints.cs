using System.Net.Http.Headers;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Mvc;

namespace QKeyAI.API.Endpoints;

/// <summary>Passes knowledge management to the engine, for administrators only.</summary>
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
                var request = context.Request;
                StreamContent? body = null;
                if (request.ContentType is { } type)
                {
                    body = new StreamContent(request.Body);
                    body.Headers.ContentType = MediaTypeHeaderValue.Parse(type);
                    body.Headers.ContentLength = request.ContentLength;
                }
                await engine.ForwardAsync(context, new HttpMethod(request.Method),
                    $"knowledge/{path}", body);
                return Results.Empty;
            }).WithMetadata(new RequestSizeLimitAttribute(LargestUpload));
    }
}
