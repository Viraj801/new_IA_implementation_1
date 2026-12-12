using Microsoft.AspNetCore.Identity;

namespace QKeyAI.API.Security;

/// <summary>Salted, slow password hashes from ASP.NET Core Identity.</summary>
public static class Passwords
{
    public const int Shortest = 10;
    public const int Longest = 128;
    private static readonly PasswordHasher<object> Hasher = new();
    private static readonly object Nobody = new();

    // Checked when an email is unknown, so the reply takes as long as for a real account.
    private static readonly string Decoy = Hash(Guid.NewGuid().ToString());

    public static string Hash(string password) => Hasher.HashPassword(Nobody, password);

    public static bool Matches(string? hash, string password)
    {
        if (password.Length > Longest)
            password = "";
        var result = Hasher.VerifyHashedPassword(Nobody, hash ?? Decoy, password);
        return hash is not null && result != PasswordVerificationResult.Failed;
    }

    public static string? Problem(string? password) =>
        password is null || password.Length < Shortest
            ? $"The password needs at least {Shortest} characters."
            : password.Length > Longest ? "The password is too long." : null;
}
