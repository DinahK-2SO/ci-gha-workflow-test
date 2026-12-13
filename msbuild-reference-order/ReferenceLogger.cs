using System;
using System.Globalization;
using System.IO;
using Microsoft.Build.Framework;

public sealed class ReferenceLogger : ILogger
{
    public LoggerVerbosity Verbosity { get; set; }
    public string Parameters { get; set; }
    private StreamWriter log;

    private void Row(BuildEventArgs e, string project, string kind, string name)
    {
        lock (log)
        {
            log.WriteLine("{0}\t{1}\t{2}\t{3}\t{4}\t{5}", e.Timestamp.ToUniversalTime().Ticks.ToString(CultureInfo.InvariantCulture),
                Path.GetFileNameWithoutExtension(project), kind, name,
                e.BuildEventContext.NodeId, e.BuildEventContext.ProjectContextId);
        }
    }

    private static bool Interesting(string task)
    {
        return task == "CL" || task == "MultiToolTask" || task == "Link" || task == "CustomBuild";
    }

    public void Initialize(IEventSource source)
    {
        log = new StreamWriter(new FileStream(Parameters, FileMode.CreateNew, FileAccess.Write, FileShare.Read));
        log.WriteLine("Ticks\tProject\tEvent\tName\tNode\tContext");
        source.ProjectStarted += (s,e) => Row(e, e.ProjectFile, "project-start", e.TargetNames);
        source.ProjectFinished += (s,e) => Row(e, e.ProjectFile, "project-end", "");
        source.TargetStarted += (s,e) => {
            if (e.TargetName == "ResolveProjectReferences") Row(e, e.ProjectFile, "reference-start", e.TargetName);
        };
        source.TargetFinished += (s,e) => {
            if (e.TargetName == "ResolveProjectReferences") Row(e, e.ProjectFile, "reference-end", e.TargetName);
        };
        source.TaskStarted += (s,e) => { if (Interesting(e.TaskName)) Row(e, e.ProjectFile, "task-start", e.TaskName); };
        source.TaskFinished += (s,e) => { if (Interesting(e.TaskName)) Row(e, e.ProjectFile, "task-end", e.TaskName); };
    }

    public void Shutdown() { if (log != null) log.Dispose(); }
}
