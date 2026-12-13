using System.Text.RegularExpressions;
using VThink.API.Database;
using VThink.API.Security;

namespace VThink.API.Endpoints;

public static partial class ChatEndpoints
{
    internal const string NoAccess = "You do not have access to this knowledge space.";

    private const string NoChat = "This chat does not exist.";

    private sealed record AskRequest(string? Space, string? Question, string? Format, bool AsTyped = false,
        string? Chat = null);

    private sealed record RenameRequest(string? Space, string? Title);

    private sealed record SuggestRequest(string? Space, string? Question, string? Text);

    [GeneratedRegex(@"\A(earlier|chat_[0-9a-f]{12})\z")]
    private static partial Regex ChatId();

    public static void MapChat(this IEndpointRouteBuilder app)
    {
        var signedIn = app.MapGroup("/api").RequireAuthorization();

        signedIn.MapGet("/me", async (AuthDatabase database, EngineClient engine, HttpContext context) =>
        {
            var user = context.SignedInUser();
            List<string> spaces;
            try
            {
                spaces = user.IsAdmin ? await engine.SpacesAsync(context.RequestAborted)
                    : await database.SpacesOfAsync(user.Id);
            }
            catch (HttpRequestException)
            {
                spaces = [];  // user management must work even when the engine is stopped
            }
            return new { user.Id, user.Email, user.DisplayName, user.IsAdmin, spaces };
        });

        signedIn.MapPost("/ask", async (AskRequest request, AuthDatabase database,
            EngineClient engine, HttpContext context) =>
        {
            var question = request.Question?.Trim() ?? "";
            if (question.Length is 0 or > 500)
                return Problem.Of("Type a question of up to 500 characters.");
            if (request.Chat is not null && !ChatId().IsMatch(request.Chat))
                return Problem.Of(NoChat, 404);
            var user = context.SignedInUser();
            if (!await MayUseAsync(database, user, request.Space))
                return Problem.Of(NoAccess, 403);
            await engine.ForwardAsync(context, HttpMethod.Post, "ask",
                JsonContent.Create(new { space = request.Space, question, userId = user.Id,
                    format = request.Format == "voice" ? "voice" : "script", asTyped = request.AsTyped,
                    chat = request.Chat }));
            return Results.Empty;
        }).RequireRateLimiting("ask");

        signedIn.MapGet("/history", (string? space, string? chat, AuthDatabase database,
            EngineClient engine, HttpContext context) => OwnChat(database, engine, context, space, chat,
                HttpMethod.Get, user => $"history?{Of(space!, user)}&chat={chat}"));

        signedIn.MapGet("/chats", (string? space, AuthDatabase database, EngineClient engine,
            HttpContext context) => OwnChat(database, engine, context, space, "earlier",
                HttpMethod.Get, user => $"chats?{Of(space!, user)}"));

        signedIn.MapPut("/chats/{chat}", (string chat, RenameRequest request, AuthDatabase database,
            EngineClient engine, HttpContext context) =>
        {
            var title = request.Title?.Trim() ?? "";
            return title.Length is 0 or > 80
                ? Task.FromResult(Problem.Of("Type a name of up to 80 characters."))
                : OwnChat(database, engine, context, request.Space, chat, HttpMethod.Put, _ => $"chats/{chat}",
                    user => new { space = request.Space, userId = user, title });
        });

        signedIn.MapDelete("/chats/{chat}", (string chat, string? space, AuthDatabase database,
            EngineClient engine, HttpContext context) => OwnChat(database, engine, context, space, chat,
                HttpMethod.Delete, user => $"chats/{chat}?{Of(space!, user)}"));

        // Anyone who may ask may suggest an answer. It is used only after an administrator approves it.
        signedIn.MapPost("/suggestions", async (SuggestRequest request, AuthDatabase database,
            EngineClient engine, HttpContext context) =>
        {
            var (question, text) = (request.Question?.Trim() ?? "", request.Text?.Trim() ?? "");
            if (question.Length is 0 or > 200 || text.Length is 0 or > 2000)
                return Problem.Of("Write a question of up to 200 characters and an answer of up to 2000.");
            var user = context.SignedInUser();
            if (!await MayUseAsync(database, user, request.Space))
                return Problem.Of(NoAccess, 403);
            await engine.ForwardAsync(context, HttpMethod.Post, "suggestions",
                JsonContent.Create(new { space = request.Space, question, text, userId = user.Id }));
            return Results.Empty;
        }).RequireRateLimiting("ask");

        // Questions made from approved files, so the same access rule applies as for asking.
        signedIn.MapGet("/expected", async (string? space, AuthDatabase database, EngineClient engine,
            HttpContext context) =>
        {
            if (!await MayUseAsync(database, context.SignedInUser(), space))
                return Problem.Of(NoAccess, 403);
            await engine.ForwardAsync(context, HttpMethod.Get,
                $"expected?space={Uri.EscapeDataString(space!)}", null);
            return Results.Empty;
        });
    }

    private static string Of(string space, uint user) =>
        $"space={Uri.EscapeDataString(space)}&userId={user}";

    /// <summary>The person's number comes from the session, so nobody reaches another person's chats.</summary>
    private static async Task<IResult> OwnChat(AuthDatabase database, EngineClient engine, HttpContext context,
        string? space, string? chat, HttpMethod method, Func<uint, string> path, Func<uint, object>? body = null)
    {
        if (chat is null || !ChatId().IsMatch(chat))
            return Problem.Of(NoChat, 404);
        var user = context.SignedInUser();
        if (!await MayUseAsync(database, user, space))
            return Problem.Of(NoAccess, 403);
        await engine.ForwardAsync(context, method, path(user.Id),
            body is null ? null : JsonContent.Create(body(user.Id)));
        return Results.Empty;
    }

    internal static async Task<bool> MayUseAsync(AuthDatabase database, User user, string? space) =>
        !string.IsNullOrEmpty(space)
        && (user.IsAdmin || (await database.SpacesOfAsync(user.Id)).Contains(space));
}
