// Tests for src/commands/transcribe.ts.
//
// They lock the behavioural contract:
//
//   - Input is validated with transcribeInputSchema (Zod).
//   - External binaries (ffmpeg, whisper) are checked via ensureDeps.
//   - Audio is extracted to wav via ffmpeg.
//   - Short inputs (< 10 min) run whisper exactly once.
//   - Long inputs (> 10 min) are split into 5-minute chunks and
//     whisper is invoked once per chunk.
//   - Chunk SRT timestamps are rebased so chunk N starts at N*300s.
//   - Output filename is `out_transcribe_<ts>.<format>`.
//   - Existing output without --force is an error.
//   - On success, the JSON result shape is
//     `{ status:'ok', output_path, duration_sec, warnings }`.
//   - exec is always called with an argv array (shell:false guarantee).
//
// Mocks:
//   - src/lib/exec      → dispatches ffprobe / ffmpeg / whisper by argv[0].
//   - src/lib/deps      → records which binaries were requested.
//   - src/lib/tmpdir    → returns a real temp dir so file existence checks
//                         against the ffmpeg wav/SRT outputs work.
//   - src/lib/disk      → no-op (never short on space).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as fs from 'node:fs/promises';
import * as fssync from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// ---------- mocks ----------------------------------------------------------

type ExecCall = { command: string; args: string[] };
const execCalls: ExecCall[] = [];

// State mutated by individual tests to steer the mocked exec behaviour.
const execState: {
  durationSec: number;
  whisperCallCount: number;
} = {
  durationSec: 60,
  whisperCallCount: 0,
};

vi.mock('../../src/lib/exec.js', () => {
  return {
    exec: vi.fn(async (command: string, args: ReadonlyArray<string>) => {
      const argv = [...args];
      execCalls.push({ command, args: argv });

      // --- ffprobe: report duration as JSON on stdout. --------------------
      if (command === 'ffprobe') {
        return {
          stdout: JSON.stringify({
            format: { duration: String(execState.durationSec) },
          }),
          stderr: '',
          code: 0,
        };
      }

      // --- ffmpeg: create whatever output file is the last argv entry. ---
      if (command === 'ffmpeg') {
        const outPath = argv[argv.length - 1];
        if (outPath && !outPath.startsWith('-')) {
          await fs.mkdir(path.dirname(outPath), { recursive: true });
          await fs.writeFile(outPath, Buffer.alloc(16));
        }
        return { stdout: '', stderr: '', code: 0 };
      }

      // --- whisper / whisper-cli / main: emit a fake SRT file. ------------
      if (
        command === 'whisper' ||
        command === 'whisper-cli' ||
        command === 'main'
      ) {
        execState.whisperCallCount += 1;

        // Find the input wav (argv after -f / --file / positional) and an
        // output basename (-of / --output-file). Be liberal: just look for
        // the first .wav arg and derive the SRT next to it.
        const wavArg = argv.find((a) => a.endsWith('.wav')) ?? '';
        // Output base: look for -of / --output-file, else use wav basename.
        let outBase = '';
        for (let i = 0; i < argv.length; i++) {
          if (argv[i] === '-of' || argv[i] === '--output-file') {
            outBase = argv[i + 1] ?? '';
            break;
          }
        }
        if (!outBase && wavArg) {
          outBase = wavArg.replace(/\.wav$/, '');
        }
        if (outBase) {
          const srtPath = outBase.endsWith('.srt') ? outBase : `${outBase}.srt`;
          await fs.mkdir(path.dirname(srtPath), { recursive: true });
          // Minimal SRT with a single cue at 00:00:00,000 -> 00:04:59,000.
          // Whisper (per chunk) emits local-time SRT; the command under
          // test must rebase cues by chunk offset when concatenating.
          const body =
            '1\n00:00:00,000 --> 00:04:59,000\nchunk cue\n\n';
          await fs.writeFile(srtPath, body);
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
      path.join(os.tmpdir(), 'claude-video-test-'),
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

// ---------- import under test (AFTER mocks) --------------------------------

import { runTranscribe } from '../../src/commands/transcribe.js';

// ---------- test scaffolding -----------------------------------------------

let workDir = '';
let inputVideo = '';

beforeEach(async () => {
  execCalls.length = 0;
  depsCalls.length = 0;
  execState.durationSec = 60;
  execState.whisperCallCount = 0;

  workDir = await fs.mkdtemp(path.join(os.tmpdir(), 'transcribe-work-'));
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

// Helper: did exec get called with a binary matching the regex as argv[0]?
function execCalledWith(re: RegExp): ExecCall[] {
  return execCalls.filter((c) => re.test(c.command));
}

// ---------- tests ----------------------------------------------------------

describe('runTranscribe — input validation (Zod)', () => {
  it('rejects unknown format', async () => {
    await expect(
      runTranscribe(
        { path: inputVideo, format: 'docx' },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects control characters in path (unsafe path)', async () => {
    await expect(
      runTranscribe(
        { path: 'foo\u0000bar.mp4' },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects `..` traversal segments in path', async () => {
    await expect(
      runTranscribe(
        { path: '../etc/passwd' },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });

  it('rejects a non-existent input file', async () => {
    await expect(
      runTranscribe(
        { path: path.join(workDir, 'does-not-exist.mp4') },
        { outDir: workDir, now: 1_700_000_000_000 },
      ),
    ).rejects.toThrow();
  });
});

describe('runTranscribe — dependency detection', () => {
  it('calls ensureDeps with ffmpeg and a whisper-family binary', async () => {
    execState.durationSec = 60;
    await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_000_000 },
    );
    expect(depsCalls.length).toBeGreaterThanOrEqual(1);
    const requested = depsCalls.flat();
    expect(requested).toContain('ffmpeg');
    // Accept whichever name the implementer standardises on.
    const hasWhisper = requested.some((b) =>
      /^(whisper|whisper-cli|main)$/.test(b),
    );
    expect(hasWhisper).toBe(true);
  });
});

describe('runTranscribe — short video (single chunk)', () => {
  it('extracts wav with ffmpeg and runs whisper exactly once', async () => {
    execState.durationSec = 60; // well under 600s

    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_000_000 },
    );

    expect(execCalledWith(/^ffmpeg$/).length).toBeGreaterThanOrEqual(1);
    const whisperCalls = execCalledWith(/^(whisper|whisper-cli|main)$/);
    expect(whisperCalls.length).toBe(1);
    expect(execState.whisperCallCount).toBe(1);

    // Return shape
    expect(result.status).toBe('ok');
    expect(typeof result.duration_sec).toBe('number');
    expect(Array.isArray(result.warnings)).toBe(true);
    expect(result.output_path).toMatch(
      /out_transcribe_\d+\.srt$/,
    );
    // Output file should actually exist on disk.
    expect(fssync.existsSync(result.output_path)).toBe(true);
  });

  it('passes an argv array to exec (shell:false guarantee)', async () => {
    execState.durationSec = 60;
    await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_000_000 },
    );
    for (const call of execCalls) {
      expect(Array.isArray(call.args)).toBe(true);
      // The binary must be the first positional arg, never a shell string
      // containing spaces/pipes/semicolons.
      expect(call.command).not.toMatch(/[;&|`$]/);
    }
  });
});

describe('runTranscribe — long video (chunked)', () => {
  it('splits >10min input into 5-minute chunks and runs whisper per chunk', async () => {
    execState.durationSec = 12 * 60; // 720s → 3 chunks at 300s each

    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_000_001 },
    );

    // ffmpeg called at least once (extract) and likely more for chunking
    expect(execCalledWith(/^ffmpeg$/).length).toBeGreaterThanOrEqual(1);

    // whisper invoked once per chunk — 720 / 300 = 3 (ceil).
    const whisperCalls = execCalledWith(/^(whisper|whisper-cli|main)$/);
    expect(whisperCalls.length).toBe(3);

    expect(result.status).toBe('ok');
    expect(result.output_path).toMatch(/out_transcribe_\d+\.srt$/);
  });

  it('rebases chunk SRT timestamps so chunks are continuous', async () => {
    execState.durationSec = 10 * 60 + 30; // 630s → 3 chunks (300,300,30)

    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_000_002 },
    );

    const srt = await fs.readFile(result.output_path, 'utf8');

    // Each chunk mock writes a single cue at 00:00:00,000 -> 00:04:59,000.
    // After rebasing, chunk-2 must start at 00:05:00,000 and
    // chunk-3 at 00:10:00,000. Assert those offsets appear in the
    // concatenated SRT.
    expect(srt).toMatch(/00:00:00,000 --> 00:04:59,000/);
    expect(srt).toMatch(/00:05:00,000 --> 00:09:59,000/);
    expect(srt).toMatch(/00:10:00,000 --> 00:14:59,000/);

    // And cue indices should be renumbered 1,2,3 (not three "1"s).
    const indexLines = srt
      .split(/\r?\n/)
      .filter((l) => /^\d+$/.test(l.trim()));
    expect(indexLines).toEqual(['1', '2', '3']);
  });
});

describe('runTranscribe — output file handling', () => {
  it('uses out_transcribe_<ts>.<format> naming', async () => {
    execState.durationSec = 30;
    const ts = 1_700_000_999_000;
    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: ts },
    );
    expect(path.basename(result.output_path)).toBe(
      `out_transcribe_${ts}.srt`,
    );
  });

  it('fails if the output file already exists and --force is not set', async () => {
    execState.durationSec = 30;
    const ts = 1_700_000_111_000;
    const existing = path.join(workDir, `out_transcribe_${ts}.srt`);
    await fs.writeFile(existing, 'pre-existing');

    await expect(
      runTranscribe(
        { path: inputVideo, format: 'srt' },
        { outDir: workDir, now: ts },
      ),
    ).rejects.toThrow();
  });

  it('overwrites when force: true is passed', async () => {
    execState.durationSec = 30;
    const ts = 1_700_000_222_000;
    const existing = path.join(workDir, `out_transcribe_${ts}.srt`);
    await fs.writeFile(existing, 'pre-existing');

    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: ts, force: true },
    );
    expect(result.output_path).toBe(existing);
    const content = await fs.readFile(existing, 'utf8');
    expect(content).not.toBe('pre-existing');
  });
});

describe('runTranscribe — JSON result shape', () => {
  it('returns { status, output_path, duration_sec, warnings }', async () => {
    execState.durationSec = 45;
    const result = await runTranscribe(
      { path: inputVideo, format: 'srt' },
      { outDir: workDir, now: 1_700_000_333_000 },
    );
    expect(Object.keys(result).sort()).toEqual(
      ['duration_sec', 'output_path', 'status', 'warnings'].sort(),
    );
    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBeGreaterThan(0);
    expect(Array.isArray(result.warnings)).toBe(true);
  });
});
