// Transcribe a video/audio file to text (srt/vtt/txt/json) using ffmpeg + whisper.

import * as fs from 'node:fs/promises';
import * as path from 'node:path';
import { transcribeInputSchema } from '../schemas/index.js';
import { exec } from '../lib/exec.js';
import { ensureDeps } from '../lib/deps.js';
import { createSessionTmpdir } from '../lib/tmpdir.js';

export interface TranscribeResult {
  status: 'ok';
  output_path: string;
  duration_sec: number;
  warnings: string[];
}

export interface TranscribeOptions {
  outDir?: string;
  force?: boolean;
  now?: number;
}

export const CHUNK_SEC = 300;
export const SINGLE_CHUNK_LIMIT = 600;

function formatTimestamp(totalMs: number): string {
  const ms = totalMs % 1000;
  const totalSec = Math.floor(totalMs / 1000);
  const s = totalSec % 60;
  const m = Math.floor(totalSec / 60) % 60;
  const h = Math.floor(totalSec / 3600);
  const pad = (n: number, w = 2) => String(n).padStart(w, '0');
  return `${pad(h)}:${pad(m)}:${pad(s)},${pad(ms, 3)}`;
}

function parseTimestamp(ts: string): number {
  const m = /^(\d+):(\d{2}):(\d{2})[,.](\d{3})$/.exec(ts.trim());
  if (!m) return 0;
  return (
    Number(m[1]) * 3600_000 +
    Number(m[2]) * 60_000 +
    Number(m[3]) * 1000 +
    Number(m[4])
  );
}

interface SrtCue {
  start: number;
  end: number;
  text: string;
}

function parseSrt(srt: string): SrtCue[] {
  const cues: SrtCue[] = [];
  const blocks = srt.replace(/\r\n/g, '\n').split(/\n\n+/);
  for (const block of blocks) {
    const lines = block.split('\n').filter((l) => l.length > 0);
    if (lines.length < 2) continue;
    let i = 0;
    if (/^\d+$/.test(lines[0].trim())) i = 1;
    const timeLine = lines[i];
    if (!timeLine) continue;
    const tm = /(\d+:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d+:\d{2}:\d{2}[,.]\d{3})/.exec(
      timeLine,
    );
    if (!tm) continue;
    const start = parseTimestamp(tm[1]);
    const end = parseTimestamp(tm[2]);
    const text = lines.slice(i + 1).join('\n');
    cues.push({ start, end, text });
  }
  return cues;
}

function cuesToSrt(cues: SrtCue[]): string {
  return (
    cues
      .map(
        (c, i) =>
          `${i + 1}\n${formatTimestamp(c.start)} --> ${formatTimestamp(c.end)}\n${c.text}`,
      )
      .join('\n\n') + '\n'
  );
}

export async function runTranscribe(
  input: unknown,
  options: TranscribeOptions = {},
): Promise<TranscribeResult> {
  const parsed = transcribeInputSchema.parse(input);
  const format = parsed.format ?? 'srt';

  // existence check
  await fs.stat(parsed.path);

  const bins = await ensureDeps(['ffmpeg', 'ffprobe', 'whisper-cli']);

  const session = await createSessionTmpdir();
  try {
    // ffprobe duration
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

    // extract wav (16kHz mono s16le)
    const wavPath = path.join(session.path, 'audio.wav');
    await exec(bins['ffmpeg'], [
      '-y',
      '-i',
      parsed.path,
      '-vn',
      '-ac',
      '1',
      '-ar',
      '16000',
      '-f',
      'wav',
      '-acodec',
      'pcm_s16le',
      wavPath,
    ]);

    // output path
    const ts = options.now ?? Date.now();
    const outDir = options.outDir ?? process.cwd();
    const outputPath = path.join(outDir, `out_transcribe_${ts}.${format}`);

    // overwrite guard
    let exists = false;
    try {
      await fs.stat(outputPath);
      exists = true;
    } catch {
      exists = false;
    }
    if (exists && !options.force) {
      throw new Error(
        `runTranscribe: output file already exists: ${outputPath} (use force:true to overwrite)`,
      );
    }

    // decide single vs chunked
    const cues: SrtCue[] = [];
    if (durationSec <= SINGLE_CHUNK_LIMIT) {
      const outBase = path.join(session.path, 'chunk_0');
      const whisperArgs = ['-f', wavPath, '-of', outBase, '--output-srt'];
      if (parsed.lang) whisperArgs.push('--language', parsed.lang);
      if (parsed.model) whisperArgs.push('--model', parsed.model);
      await exec(bins['whisper-cli'], whisperArgs);
      const srt = await fs.readFile(`${outBase}.srt`, 'utf8');
      cues.push(...parseSrt(srt));
    } else {
      const chunkCount = Math.ceil(durationSec / CHUNK_SEC);
      for (let i = 0; i < chunkCount; i++) {
        const chunkWav = path.join(session.path, `chunk_${i}.wav`);
        const start = i * CHUNK_SEC;
        await exec(bins['ffmpeg'], [
          '-y',
          '-i',
          wavPath,
          '-ss',
          String(start),
          '-t',
          String(CHUNK_SEC),
          '-ac',
          '1',
          '-ar',
          '16000',
          '-f',
          'wav',
          '-acodec',
          'pcm_s16le',
          chunkWav,
        ]);
        const outBase = path.join(session.path, `chunk_${i}`);
        const whisperArgs = ['-f', chunkWav, '-of', outBase, '--output-srt'];
        if (parsed.lang) whisperArgs.push('--language', parsed.lang);
        if (parsed.model) whisperArgs.push('--model', parsed.model);
        await exec(bins['whisper-cli'], whisperArgs);
        const srt = await fs.readFile(`${outBase}.srt`, 'utf8');
        const chunkCues = parseSrt(srt);
        const offsetMs = i * CHUNK_SEC * 1000;
        for (const c of chunkCues) {
          cues.push({
            start: c.start + offsetMs,
            end: c.end + offsetMs,
            text: c.text,
          });
        }
      }
    }

    // serialize per format
    let body: string;
    if (format === 'srt') {
      body = cuesToSrt(cues);
    } else if (format === 'vtt') {
      body =
        'WEBVTT\n\n' +
        cues
          .map(
            (c) =>
              `${formatTimestamp(c.start).replace(',', '.')} --> ${formatTimestamp(c.end).replace(',', '.')}\n${c.text}`,
          )
          .join('\n\n') +
        '\n';
    } else if (format === 'txt') {
      body = cues.map((c) => c.text).join('\n') + '\n';
    } else {
      body = JSON.stringify(
        { cues: cues.map((c) => ({ start: c.start / 1000, end: c.end / 1000, text: c.text })) },
        null,
        2,
      );
    }

    await fs.mkdir(outDir, { recursive: true });
    await fs.writeFile(outputPath, body);

    return {
      status: 'ok',
      output_path: outputPath,
      duration_sec: durationSec,
      warnings: [],
    };
  } finally {
    await session.cleanup().catch(() => undefined);
  }
}
