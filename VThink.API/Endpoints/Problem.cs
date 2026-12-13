namespace VThink.API.Endpoints;

public static class Problem
{
    /// <summary>All errors have the same shape: {"error": "message"}.</summary>
    public static IResult Of(string message, int status = StatusCodes.Status400BadRequest) =>
        Results.Json(new { error = message }, statusCode: status);
}
