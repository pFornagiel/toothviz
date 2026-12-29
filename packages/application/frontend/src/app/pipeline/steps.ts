import {
  BackendStepName,
  ClientStepName,
  UploadKind,
  type LoadingStepId,
} from "@/api/types";
import type { UploadPayload } from "./types";
 
export function createUploadPrefixSteps(payload: UploadPayload): LoadingStepId[] {
  return [
    ...payload.uploads.map((u) => u.stepId),
    ClientStepName.FinalizeUpload,
  ];
}
 
/** Mirrors the step chain the backend builds, so the list is right before the job starts. */
export function expectedServerSteps(payload: UploadPayload): LoadingStepId[] {
  const auto: LoadingStepId[] = [];
  if (payload.uploads.some((u) => u.kind === UploadKind.DicomZip)) {
    auto.push(BackendStepName.DicomToNifti);
  }
  auto.push(BackendStepName.DownscaleVolume);
  return [...auto, ...payload.pipelines.map((p) => p.name)];
}
 
export function createLoadingSteps(payload: UploadPayload): LoadingStepId[] {
  return [...createUploadPrefixSteps(payload), ...expectedServerSteps(payload)];
}

/**
 * True once the scan has its final size. Before that, only the original upload exists,
 * which can be too large for the viewer to draw.
 */
export function isScanPrepared(steps: LoadingStepId[], completedSteps: Set<number>): boolean {
  return completedSteps.has(steps.indexOf(BackendStepName.DownscaleVolume));
}
