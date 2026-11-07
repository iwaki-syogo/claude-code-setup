// `frames` command: extract still frames from a video via ffmpeg.
//
// Flow:
//   1. Validate input via framesInputSchema (mutually exclusive every/count/maxFrames).
//   2. Verify the input file exists on disk.
//   3. Ensure ffmpeg/ffprobe are installed.
//   4. Allocate a session tmpdir under /tmp/claude-video/<uuid>/ (kept on
//      success so the returned frame paths exist; removed only on error).
//   5. Guard free disk space.
//   6. Probe duration with ffprobe.
//   7. Compute sampling interval from count / every / maxFrames (default 60).
//   8. Extract frames with ffmpeg using `-vf fps=1/<interval>`.

import { stat } from 'node:fs/promises';
import * as path from 'node:path';

import { exec } from '../lib/exec.js';
import { createSessionTmpdir } from '../lib/tmpdir.js';
import { ensureFreeSpace } from '../lib/disk.js';
import { ensureDeps } from '../lib/deps.js';
import { framesInputSchema } from '../schemas/index.js';

export interface FramesResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
  frames: string[];
}

const DEFAULT_MAX_FRAMES = 60;
// Conservative per-session disk budget for extracted JPEGs.
const REQUIRED_BYTES = 64 * 1024 * 1024;

export async function handleFrames(input: unknown): Promise<FramesResult> {
  const parsed = framesInputSchema.parse(input);

  // Existence check. Let ENOENT and friends surface as real errors.
  const st = await stat(parsed.path);
  if (!st.isFile()) {
    throw new Error(`handleFrames: not a regular file: ${parsed.path}`);
  }

  const bins = await ensureDeps(['ffmpeg', 'ffprobe']);

  const session = await createSessionTmpdir({ keep: true });
  try {
    await ensureFreeSpace(session.path, REQUIRED_BYTES);

    // --- Probe duration ----------------------------------------------------
    const probe = await exec(bins['ffprobe'], [
      '-v',
      'error',
      '-show_entries',
      'format=duration',
      '-of',
      'default=noprint_wrappers=1:nokey=1',
      parsed.path,
    ]);
    const duration_sec = Number.parseFloat(probe.stdout.trim());
    if (!Number.isFinite(duration_sec) || duration_sec <= 0) {
      throw new Error(
        `handleFrames: ffprobe returned invalid duration: ${probe.stdout}`,
      );
    }

    // --- Compute sampling interval + expected frame count -----------------
    const warnings: string[] = [];
    const maxCap = parsed.maxFrames ?? DEFAULT_MAX_FRAMES;

    let interval: number;
    let frameCount: number;

    if (parsed.count !== undefined) {
      frameCount = Math.min(parsed.count, maxCap);
      if (parsed.count > maxCap) {
        warnings.push(
          `requested count ${parsed.count} exceeds cap ${maxCap}; truncating`,
        );
      }
      interval = duration_sec / frameCount;
    } else if (parsed.every !== undefined) {
      interval = parsed.every;
      frameCount = Math.max(1, Math.floor(duration_sec / interval));
      if (frameCount > maxCap) {
        warnings.push(
          `frame count ${frameCount} exceeds cap ${maxCap}; truncating`,
        );
        frameCount = maxCap;
      }
    } else {
      frameCount = Math.min(maxCap, Math.max(1, Math.floor(duration_sec)));
      interval = duration_sec / frameCount;
    }

    const intervalArg = Number.isInteger(interval)
      ? String(interval)
      : interval.toFixed(3).replace(/\.?0+$/, '');

    const outPattern = path.join(session.path, 'frame_%04d.jpg');

    // --- Extract frames ----------------------------------------------------
    await exec(bins['ffmpeg'], [
      '-nostdin',
      '-y',
      '-i',
      parsed.path,
      '-vf',
      `fps=1/${intervalArg}`,
      '-frames:v',
      String(frameCount),
      '-q:v',
      '2',
      outPattern,
    ]);

    const frames: string[] = [];
    for (let i = 1; i <= frameCount; i++) {
      frames.push(
        path.join(session.path, `frame_${String(i).padStart(4, '0')}.jpg`),
      );
    }

    return {
      status: 'ok',
      output_path: session.path,
      duration_sec,
      warnings,
      frames,
    };
  } catch (err) {
    // Only on failure: the frames are the result on success, so the dir is kept.
    try { await session.cleanup(); } catch { /* best-effort */ }
    throw err;
  }
}
