using System.Text.Json;
using System.Text.RegularExpressions;

namespace VThink.API.Tests;

/// <summary>
/// Reads contracts/*.json, so the stand-in engine accepts only what the real engine offers.
/// </summary>
public sealed class Contracts
{
    private sealed record Promise(string Method, Regex Path, int Places, string[] BodyFields, string[] Query);

    private readonly List<Promise> _promises = [];

    public Contracts()
    {
        var folder = new DirectoryInfo(AppContext.BaseDirectory);
        while (!Directory.Exists(Path.Combine(folder.FullName, "contracts")))
            folder = folder.Parent ?? throw new DirectoryNotFoundException("contracts");
        foreach (var file in Directory.GetFiles(Path.Combine(folder.FullName, "contracts"), "*.json"))
        {
            using var document = JsonDocument.Parse(File.ReadAllText(file));
            foreach (var path in document.RootElement.GetProperty("paths").EnumerateObject())
                foreach (var method in path.Value.EnumerateObject())
                    _promises.Add(new(method.Name.ToUpperInvariant(),
                        new("\\A" + Regex.Replace(path.Name, "\\{\\w+\\}", "[^/]+") + "\\z"),
                        path.Name.Count(letter => letter == '{'),
                        BodyFields(document.RootElement, method.Value), Query(method.Value)));
        }
    }

    /// <summary>Why the real engine would refuse this request, or null.</summary>
    public string? ProblemWith(string method, string path, string[] query, string? type, string body)
    {
        var promise = _promises.Where(item => item.Method == method && item.Path.IsMatch(path))
            .MinBy(item => item.Places);
        if (promise is null)
            return $"{method} {path} is in no contract";
        if (promise.Query.Except(query).FirstOrDefault() is { } missing)
            return $"{method} {path} needs ?{missing}=";
        if (promise.BodyFields.Length == 0)
            return null;
        if (type?.StartsWith("application/json") != true)
            return $"{method} {path} needs a JSON body";
        using var sent = JsonDocument.Parse(body);
        return promise.BodyFields.FirstOrDefault(name => !sent.RootElement.TryGetProperty(name, out _))
            is { } field ? $"{method} {path} needs the field {field}" : null;
    }

    private static string[] Query(JsonElement method) =>
        !method.TryGetProperty("parameters", out var parameters) ? []
            : parameters.EnumerateArray().Where(item => item.GetProperty("in").GetString() == "query"
                    && item.TryGetProperty("required", out var required) && required.GetBoolean())
                .Select(item => item.GetProperty("name").GetString()!).ToArray();

    private static string[] BodyFields(JsonElement document, JsonElement method)
    {
        if (!method.TryGetProperty("requestBody", out var body)
            || !body.GetProperty("content").TryGetProperty("application/json", out var json))
            return [];
        var name = json.GetProperty("schema").GetProperty("$ref").GetString()!.Split('/')[^1];
        var schema = document.GetProperty("components").GetProperty("schemas").GetProperty(name);
        return schema.TryGetProperty("required", out var required)
            ? required.EnumerateArray().Select(item => item.GetString()!).ToArray() : [];
    }
}
