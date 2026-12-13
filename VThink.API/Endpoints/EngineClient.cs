using System.Net.Http.Headers;
using System.Security.Claims;
using System.Text.Json;
using VThink.API.Database;

namespace VThink.API.Endpoints;

/// <summary>Talks to the Python engine, which accepts requests only from this PC and this API.</summary>
public sealed class EngineClient(HttpClient http)
{
    public const string Unavailable =
        "The AI engine is not running. Start VThink.SI with scripts\\start.ps1.";

    public async Task<List<string>> SpacesAsync(CancellationToken stop)
    {
        using var response = await http.GetAsync("knowledge/bundles", stop);
        response.EnsureSuccessStatusCode();
        using var bundles = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(stop));
        return bundles.RootElement.EnumerateArray()
            .Select(bundle => bundle.GetProperty("spaceId").GetString()!)
            .Distinct().Order().ToList();
    }

    public async Task<bool> BackupIsDueAsync(CancellationToken stop)
    {
        using var response = await http.GetAsync("backup", stop);
        response.EnsureSuccessStatusCode();
        using var status = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(stop));
        return status.RootElement.GetProperty("due").GetBoolean();
    }

    public async Task RunBackupAsync(LoginCopy login, CancellationToken stop)
    {
        using var response = await http.PostAsJsonAsync("backup/run", new { login }, stop);
        response.EnsureSuccessStatusCode();
    }

    /// <summary>Passes an upload on without keeping it in memory.</summary>
    public static HttpContent? BodyOf(HttpRequest request)
    {
        if (request.ContentType is not { } type)
            return null;
        var body = new StreamContent(request.Body);
        body.Headers.ContentType = MediaTypeHeaderValue.Parse(type);
        body.Headers.ContentLength = request.ContentLength;
        return body;
    }

    /// <summary>Sends a request to the engine and copies its reply to the browser.</summary>
    public async Task ForwardAsync(HttpContext context, HttpMethod method, string path,
        HttpContent? content)
    {
        using var request = new HttpRequestMessage(method, path) { Content = content };
        request.Headers.Add("X-Actor", "user:" + context.User.FindFirstValue(ClaimTypes.NameIdentifier));
        using var reply = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead,
            context.RequestAborted);
        var response = context.Response;
        var status = (int)reply.StatusCode;
        // Errors with a message for people pass through; technical ones are replaced.
        if (status is 401 or 422 || status >= 500 && status != 503)
        {
            response.StatusCode = status == 422 ? 400 : 502;
            await response.WriteAsJsonAsync(new { error = status == 422
                ? "Some of the entered values are not valid."
                : "The AI engine had a problem. Please try again." });
            return;
        }
        response.StatusCode = status;
        response.ContentType = reply.Content.Headers.ContentType?.ToString();
        if (reply.Content.Headers.ContentDisposition is { } name)
            response.Headers.ContentDisposition = name.ToString();
        await reply.Content.CopyToAsync(response.Body, context.RequestAborted);
    }
}
