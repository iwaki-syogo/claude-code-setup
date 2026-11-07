// Understand a video: contact-sheet + transcription.

import * as fs from 'node:fs/promises';
import * as path from 'node:path';

import { understandInputSchema } from '../schemas/index.js';
import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { createSessionTmpdir } from '../lib/tmpdir.js';
import { runTranscribe } from './transcribe.js';

export interface UnderstandResult {
  status: 'ok';
  output_path: string;
  srt_path: string;
  duration_sec: number;
  warnings: string[];
}

export interface UnderstandOptions {
  outDir?: string;
  force?: boolean;
  now?: number;
}

const DEFAULT_MAX_FRAMES = 60;

/**
 * Compute a tile grid (cols x rows) that fits `frameCount` cells.
 * Prefers roughly square layouts.
 */
function tileGrid(frameCount: number): { cols: number; rows: number } {
  if (frameCount <= 1) return { cols: 1, rows: 1 };
  const cols = Math.ceil(Math.sqrt(frameCount));
  // Use ceil so that cols * rows >= frameCount (all frames fit in the grid).
  const rows = Math.ceil(frameCount / cols);
  return { cols, rows: Math.max(1, rows) };
}

export async function runUnderstand(
  input: unknown,
  options: UnderstandOptions = {},
): Promise<UnderstandResult> {
  const parsed = understandInputSchema.parse(input);

  // Existence check
  await fs.stat(parsed.path);

  const bins = await ensureDeps(['ffmpeg', 'ffprobe']);

  const session = await createSessionTmpdir();
  const warnings: string[] = [];

  try {
    // 1. Probe duration
    const probe = await exec(bins['ffprobe'], [
      '-v',
      'error',
      '-show_entries',
      'format=duration',
      '-of',
      'json',
      parsed.path,
    ]);

    let durationSec = 0;
    try {
      const j = JSON.parse(probe.stdout);
      durationSec = Number(j?.format?.duration ?? 0);
    } catch {
      durationSec = 0;
    }

    // 2. Compute frame sampling
    if (!Number.isFinite(durationSec) || durationSec <= 0) {
      throw new Error(`runUnderstand: invalid or zero duration: ${durationSec}`);
    }
    const maxFrames = parsed.maxFrames ?? DEFAULT_MAX_FRAMES;
    const frameCount = Math.min(maxFrames, Math.max(1, Math.floor(durationSec)));
    const interval = durationSec / frameCount;
    const { cols, rows } = tileGrid(frameCount);

    // 3. ffmpeg tile filter → single contact sheet JPEG
    const contactSheet = path.join(session.path, 'contact_sheet.jpg');

    const intervalArg = Number.isInteger(interval)
      ? String(interval)
      : interval.toFixed(3).replace(/\.?0+$/, '');

    await exec(bins['ffmpeg'], [
      '-nostdin',
      '-y',
      '-i',
      parsed.path,
      '-vf',
      `fps=1/${intervalArg},scale=320:-1,tile=${cols}x${rows}`,
      '-frames:v',
      '1',
      '-q:v',
      '5',
      contactSheet,
    ]);

    // 4. Transcribe (delegate to runTranscribe)
    const outDir = options.outDir ?? process.cwd();
    const now = options.now ?? Date.now();

    const transcribeInput: Record<string, unknown> = { path: parsed.path };
    if (parsed.lang) transcribeInput.lang = parsed.lang;
    if (parsed.model) transcribeInput.model = parsed.model;
    const transcribeResult = await runTranscribe(
      transcribeInput,
      { outDir, now },
    );

    const srtPath = transcribeResult.output_path;
    if (transcribeResult.warnings.length > 0) {
      warnings.push(...transcribeResult.warnings);
    }

    // Copy contact sheet from session tmpdir to outDir before cleanup
    await fs.mkdir(outDir, { recursive: true });
    const finalContactSheet = path.join(outDir, `contact_sheet_${now}.jpg`);
    await fs.copyFile(contactSheet, finalContactSheet);

    return {
      status: 'ok',
      output_path: finalContactSheet,
      srt_path: srtPath,
      duration_sec: durationSec,
      warnings,
    };
  } finally {
    await session.cleanup().catch(() => undefined);
  }
}
