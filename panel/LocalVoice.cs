using System.Collections.Concurrent;
using System.Runtime.InteropServices;

namespace QPet;

internal sealed class LocalVoice : IDisposable
{
    private sealed record Request(string? Line, int Volume, TaskCompletionSource<bool> Done);
    private readonly BlockingCollection<Request> requests = new();
    private Thread? worker;
    internal Task<bool> SayAsync(string line, int volume) => Send(line, volume);
    internal Task<bool> SilenceAsync() => worker is null ? Task.FromResult(true) : Send(null, 0);

    private Task<bool> Send(string? line, int volume)
    {
        if (worker is null)
        {
            worker = new Thread(Run) { IsBackground = true, Name = "Q-PET offline voice" };
            worker.SetApartmentState(ApartmentState.STA);
            worker.Start();
        }
        var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        requests.Add(new(line, volume, completion));
        return completion.Task;
    }

    private void Run()
    {
        dynamic? speaker = null;
        try
        {
            foreach (var request in requests.GetConsumingEnumerable())
            {
                try
                {
                    if (request.Line is null && speaker is null) { request.Done.SetResult(true); continue; }
                    if (speaker is null)
                    {
                        var type = Type.GetTypeFromProgID("SAPI.SpVoice") ?? throw new COMException();
                        speaker = Activator.CreateInstance(type) ?? throw new COMException();
                        dynamic choices = speaker.GetVoices("Language=804", "");
                        try { if (choices.Count > 0) { dynamic chinese = choices.Item(0); try { speaker.Voice = chinese; } finally { Marshal.FinalReleaseComObject(chinese); } } }
                        finally { Marshal.FinalReleaseComObject(choices); }
                    }
                    speaker.Volume = Math.Clamp(request.Volume, 0, 100);
                    // ASYNC | PURGEBEFORESPEAK | IS_NOT_XML. Only fixed local role lines reach SAPI.
                    speaker.Speak(request.Line ?? "", 1 | 2 | 16);
                    request.Done.SetResult(true);
                }
                catch (Exception ex) when (ex is COMException or InvalidCastException or System.Reflection.TargetInvocationException or Microsoft.CSharp.RuntimeBinder.RuntimeBinderException)
                { request.Done.SetResult(false); }
            }
        }
        finally { if (speaker is not null) Marshal.FinalReleaseComObject(speaker); }
    }

    public void Dispose() { requests.CompleteAdding(); worker?.Join(); requests.Dispose(); }
}
