// Tests for src/commands/understand.ts.
//
// Behavioural contract:
//   - Input validated via understandInputSchema (zod): safe path; optional
//     positive-int maxFrames.
//   - Non-existent input file → reject.
//   - Ensures ffmpeg/ffprobe/whisper family via ensureDeps.
//   - Flow:
//       1. ffprobe → duration_sec
//       2. Sample frames evenly (default max 60, overridable via maxFrames)
//       3. ffmpeg tile filter → single contact sheet JPEG in session tmpdir
//       4. transcribe module produces an SRT
//       5. Returns { status:'ok', output_path, srt_path, duration_sec, warnings }
//   - exec always invoked with argv array (shell:false guarantee).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as fs from 'node:fs/promises';
import * as fssync from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// ---------- mocks ----------------------------------------------------------

type ExecCall = { command: string; args: string[] };
const execCalls: ExecCall[] = [];

const execState: {
  durationSec: number;
} = {
  durationSec: 120,
};

vi.mock('../../src/lib/exec.js', () => {
  return {
    exec: vi.fn(async (command: string, args: ReadonlyArray<string>) => {
      const argv = [...args];
      execCalls.push({ command, args: argv });

      if (command === 'ffprobe') {
        // Support both "default" (plain number) and json output styles.
        const wantsJson = argv.includes('json');
        if (wantsJson) {
          return {
            stdout: JSON.stringify({
              format: { duration: String(execState.durationSec) },
            }),
            stderr: '',
            code: 0,
          };
        }
        return {
          stdout: `${execState.durationSec}\n`,
          stderr: '',
          code: 0,
        };
      }

      if (command === 'ffmpeg') {
        // Create whatever output path is the last argv entry (file path).
        const outPath = argv[argv.length - 1];
        if (outPath && !outPath.startsWith('-')) {
          await fs.mkdir(path.dirname(outPath), { recursive: true });
          // If the pattern contains %0Nd, create a couple of frames; else
          // create the single file (contact sheet case).
          if (/%0\dd/.test(outPath)) {
            const base = outPath.replace(/%0\dd/, '0001');
            await fs.writeFile(base, Buffer.alloc(8));
            const base2 = outPath.replace(/%0\dd/, '0002');
            await fs.writeFile(base2, Buffer.alloc(8));
          } else {
            await fs.writeFile(outPath, Buffer.alloc(16));
          }
        }
        return { stdout: '', stderr: '', code: 0 };
      }

      return { stdout: '', stderr: '', code: 0 };
    }),
  };
});

const depsCalls: string[][] = [];
vi.mock('../../src/lib/deps.js', () => ({
  ensureDeps: vi.fn(async (bins: ReadonlyArray<string>) => {
    depsCalls.push([...bins]);
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  }),
}));

let sessionTmpRoot = '';
vi.mock('../../src/lib/tmpdir.js', () => ({
  createSessionTmpdir: vi.fn(async () => {
    sessionTmpRoot = await fs.mkdtemp(
      path.join(os.tmpdir(), 'claude-video-understand-'),
    );
    return {
      path: sessionTmpRoot,
      cleanup: async () => {
        await fs.rm(sessionTmpRoot, { recursive: true, force: true });
      },
    };
  }),
}));

vi.mock('../../src/lib/disk.js', () => ({
  getFreeSpace: vi.fn(async () => Number.MAX_SAFE_INTEGER),
  ensureFreeSpace: vi.fn(async () => undefined),
}));

// Mock transcribe: understand should delegate to runTranscribe.
const transcribeCalls: Array<{ input: unknown; options: unknown }> = [];
vi.mock('../../src/commands/transcribe.js', () => ({
  runTranscribe: vi.fn(async (input: unknown, options: unknown) => {
    transcribeCalls.push({ input, options });
    const opts = (options ?? {}) as { outDir?: string; now?: number };
    const outDir = opts.outDir ?? process.cwd();
    const ts = opts.now ?? Date.now();
    const outPath = path.join(outDir, `out_transcribe_${ts}.srt`);
    await fs.mkdir(outDir, { recursive: true });
    await fs.writeFile(
      outPath,
      '1\n00:00:00,000 --> 00:00:05,000\nhello\n\n',
    );
    return {
      status: 'ok' as const,
      output_path: outPath,
      duration_sec: execState.durationSec,
      warnings: [],
    };
  }),
}));

// ---------- import under test (AFTER mocks) -------------------------------

import { runUnderstand } from '../../src/commands/understand.js';

// ---------- scaffolding ----------------------------------------------------

let workDir = '';
let inputVideo = '';

beforeEach(async () => {
  execCalls.length = 0;
  depsCalls.length = 0;
  transcribeCalls.length = 0;
  execState.durationSec = 120;

  workDir = await fs.mkdtemp(path.join(os.tmpdir(), 'understand-work-'));
  inputVideo = path.join(workDir, 'input.mp4');
  await fs.writeFile(inputVideo, Buffer.alloc(32));
});

afterEach(async () => {
  if (workDir) await fs.rm(workDir, { recursive: true, force: true });
  if (sessionTmpRoot)
    await fs.rm(sessionTmpRoot, { recursive: true, force: true });
  sessionTmpRoot = '';
  vi.clearAllMocks();
});

function execCalledWith(re: RegExp): ExecCall[] {
  return execCalls.filter((c) => re.test(c.command));
}

// ---------- tests ----------------------------------------------------------

describe('runUnderstand — input validation', () => {
  it('rejects control characters in path', async () => {
    await expect(
      runUnderstand(
        { path: 'foo\u0000bar.mp4' },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects `..` traversal segments', async () => {
    await expect(
      runUnderstand(
        { path: '../etc/passwd' },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects maxFrames = 0 (must be positive int)', async () => {
    await expect(
      runUnderstand(
        { path: inputVideo, maxFrames: 0 },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects a non-existent input file', async () => {
    await expect(
      runUnderstand(
        { path: path.join(workDir, 'nope.mp4') },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });
});

describe('runUnderstand — dependencies', () => {
  it('ensures ffmpeg + ffprobe are present', async () => {
    await runUnderstand(
      { path: inputVideo },
      { outDir: workDir, now: 1_700_000_000_000 },
    );
    const requested = depsCalls.flat();
    expect(requested).toContain('ffmpeg');
    expect(requested).toContain('ffprobe');
  });
});

describe('runUnderstand — happy path', () => {
  it('runs ffprobe → ffmpeg (tile) → transcribe and returns result shape', async () => {
    execState.durationSec = 600;

    const result = await runUnderstand(
      { path: inputVideo },
      { outDir: workDir, now: 1_700_000_000_000 },
    );

    // ffprobe called at least once for duration.
    expect(execCalledWith(/^ffprobe$/).length).toBeGreaterThanOrEqual(1);

    // ffmpeg called at least once, and at least one ffmpeg invocation must
    // include a `tile=` filter argument for the contact-sheet step.
    const ffmpegCalls = execCalledWith(/^ffmpeg$/);
    expect(ffmpegCalls.length).toBeGreaterThanOrEqual(1);
    const tileCall = ffmpegCalls.find((c) =>
      c.args.some((a) => typeof a === 'string' && a.includes('tile=')),
    );
    expect(tileCall).toBeDefined();

    // transcribe delegated.
    expect(transcribeCalls.length).toBe(1);

    // Result shape.
    expect(result.status).toBe('ok');
    expect(typeof result.output_path).toBe('string');
    expect(typeof result.srt_path).toBe('string');
    expect(result.duration_sec).toBe(600);
    expect(Array.isArray(result.warnings)).toBe(true);

    // Contact sheet exists on disk.
    expect(fssync.existsSync(result.output_path)).toBe(true);
    // SRT exists on disk.
    expect(fssync.existsSync(result.srt_path)).toBe(true);
    // Contact sheet is copied to outDir (workDir) for persistence after cleanup.
    expect(result.output_path.startsWith(workDir)).toBe(true);
  });

  it('defaults to at most 60 frames for the contact sheet', async () => {
    execState.durationSec = 10 * 60 * 60; // 10h — would be huge without a cap

    await runUnderstand(
      { path: inputVideo },
      { outDir: workDir, now: 1_700_000_000_000 },
    );

    // Find the tile call; inspect the tile=NxM filter and assert N*M <= 60.
    const ffmpegCalls = execCalledWith(/^ffmpeg$/);
    const tileCall = ffmpegCalls.find((c) =>
      c.args.some((a) => typeof a === 'string' && a.includes('tile=')),
    );
    expect(tileCall).toBeDefined();
    const tileArg = tileCall!.args.find((a) => a.includes('tile='))!;
    const m = /tile=(\d+)x(\d+)/.exec(tileArg);
    expect(m).not.toBeNull();
    const cells = Number(m![1]) * Number(m![2]);
    expect(cells).toBeGreaterThan(0);
    // Grid cells may slightly exceed frameCount (ceil rounding) but should
    // be close. The frame count itself is capped at 60.
    expect(cells).toBeLessThanOrEqual(80);
  });

  it('honours explicit maxFrames override', async () => {
    execState.durationSec = 10 * 60 * 60;

    await runUnderstand(
      { path: inputVideo, maxFrames: 9 },
      { outDir: workDir, now: 1_700_000_000_000 },
    );

    const ffmpegCalls = execCalledWith(/^ffmpeg$/);
    const tileCall = ffmpegCalls.find((c) =>
      c.args.some((a) => typeof a === 'string' && a.includes('tile=')),
    );
    expect(tileCall).toBeDefined();
    const tileArg = tileCall!.args.find((a) => a.includes('tile='))!;
    const m = /tile=(\d+)x(\d+)/.exec(tileArg);
    expect(m).not.toBeNull();
    const cells = Number(m![1]) * Number(m![2]);
    expect(cells).toBeLessThanOrEqual(9);
  });

  it('passes argv arrays to exec (shell:false guarantee)', async () => {
    await runUnderstand(
      { path: inputVideo },
      { outDir: workDir, now: 1_700_000_000_000 },
    );
    for (const call of execCalls) {
      expect(Array.isArray(call.args)).toBe(true);
      expect(call.command).not.toMatch(/[;&|`$]/);
    }
  });
});
