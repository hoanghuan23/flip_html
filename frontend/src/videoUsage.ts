import type { PipelineUsage, ProjectDraft, VideoJob } from "./types";

// API counters are absolute snapshots. Replace each stage; never add polls together.
export function videoUsage(project: ProjectDraft, response?: VideoJob): PipelineUsage | undefined {
  const job = response && response.id === project.videoJobId && response.projectId === project.id ? response : undefined;
  const sources = [project.snapshot?.tokenUsage, job?.graphics?.result?.tokenUsage,
    project.tokenUsage, job?.script?.tokenUsage, job?.graphics?.tokenUsage];
  const usage = Object.assign({}, ...sources.map((source) => Object.fromEntries(
    Object.entries(source ?? {}).filter(([, value]) => value !== undefined),
  ))) as PipelineUsage;
  return Object.keys(usage).length ? usage : undefined;
}
