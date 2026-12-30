import type { PipelineUsage, ProjectDraft, VideoJob } from "./types";

// API counters are absolute snapshots. Replace each stage; never add polls together.
export function videoUsage(project: ProjectDraft, response?: VideoJob): PipelineUsage | undefined {
  const job = response && response.id === project.videoJobId && response.projectId === project.id ? response : undefined;
  // A checkpoint snapshot replaces earlier unallocated thread totals, including after reload.
  // A chat edit replaces the snapshot while the finished job stays cached; prefer the newer snapshot.
  const edited = !!project.snapshot && !!job?.graphics?.result && job.graphics.result.id !== project.snapshot.id;
  const latest = (edited ? project.snapshot?.tokenUsage : undefined) ?? job?.graphics?.tokenUsage ??
    job?.graphics?.result?.tokenUsage ?? project.snapshot?.tokenUsage;
  if (latest?.script?.checkpoint || latest?.agent_first) {
    return { ...(project.tokenUsage?.phase_edits ? { phase_edits: project.tokenUsage.phase_edits } : {}), ...latest };
  }
  const sources = [project.snapshot?.tokenUsage, job?.graphics?.result?.tokenUsage,
    project.tokenUsage, job?.script?.tokenUsage, job?.graphics?.tokenUsage];
  const usage = Object.assign({}, ...sources.map((source) => Object.fromEntries(
    Object.entries(source ?? {}).filter(([, value]) => value !== undefined),
  ))) as PipelineUsage;
  return Object.keys(usage).length ? usage : undefined;
}
