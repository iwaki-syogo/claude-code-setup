// TDD tests for src/commands/subtitle.ts
//
// Behavioural contract:
//   - Input is validated with subtitleInputSchema (Zod).
//   - Video and SRT files must exist on disk.
//   - Output file collision is an error unless force=true.
//   - burn=true  -> ffmpeg -vf "subtitles=..." (hard subs)
//   - burn=false -> ffmpeg -c:s mov_text (soft subs, default)
//   - Duration is probed from the input video via ffprobe.
//   - exec is always called with an argv array (shell:false guarantee).

import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

// ---------- mocks ----------------------------------------------------------

vi.mock('../../src/lib/exec', () => ({
  exec: vi.fn(),
}));
vi.mock('../../src/lib/deps', () => ({
  ensureDeps: vi.fn(async (bins: ReadonlyArray<string>) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  }),
}));

import { handleSubtitle } from '../../src/commands/subtitle';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);

// ---------- test scaffolding -----------------------------------------------

let dir: string;
let tmpVideo: string;
let tmpSrt: string;

beforeEach(() => {
  mockedExec.mockReset();
  mockedEnsureDeps.mockReset();
  mockedEnsureDeps.mockImplementation(async (bins: ReadonlyArray<string>) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  });

  // Default exec mock: ffprobe returns duration, ffmpeg succeeds.
  mockedExec.mockImplementation(async (command: string) => {
    if (command === 'ffprobe') {
      return {
        stdout: '42.5\n',
        stderr: '',
        code: 0,
      };
    }
    // ffmpeg
    return { stdout: '', stderr: '', code: 0 };
  });

  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'video-subtitle-test-'));
  tmpVideo = path.join(dir, 'sample.mp4');
  tmpSrt = path.join(dir, 'sample.srt');
  fs.writeFileSync(tmpVideo, 'fake video');
  fs.writeFileSync(tmpSrt, 'fake srt');
});

afterEach(() => {
  if (dir) fs.rmSync(dir, { recursive: true, force: true });
});

// ---------- tests ----------------------------------------------------------

describe('handleSubtitle - input validation', () => {
  it('rejects invalid input (missing video)', async () => {
    await expect(
      handleSubtitle({ srt: tmpSrt }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects invalid input (missing srt)', async () => {
    await expect(
      handleSubtitle({ video: tmpVideo }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal', async () => {
    await expect(
      handleSubtitle({ video: '../etc/passwd', srt: tmpSrt }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });
});

describe('handleSubtitle - file existence', () => {
  it('throws when video file not found', async () => {
    await expect(
      handleSubtitle({
        video: path.join(dir, 'nonexistent.mp4'),
        srt: tmpSrt,
      }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
  });

  it('throws when srt file not found', async () => {
    await expect(
      handleSubtitle({
        video: tmpVideo,
        srt: path.join(dir, 'nonexistent.srt'),
      }),
    ).rejects.toThrow(/not found|does not exist|ENOENT/i);
  });
});

describe('handleSubtitle - burn mode (hard subs)', () => {
  it('passes -vf subtitles=... in ffmpeg args when burn=true', async () => {
    const output = path.join(dir, 'out.mp4');

    const result = await handleSubtitle({
      video: tmpVideo,
      srt: tmpSrt,
      burn: true,
      output,
    });

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe(output);
    expect(result.duration_sec).toBe(42.5);
    expect(Array.isArray(result.warnings)).toBe(true);

    // Find the ffmpeg call (not ffprobe)
    const ffmpegCalls = mockedExec.mock.calls.filter(
      (c) => c[0] === 'ffmpeg',
    );
    expect(ffmpegCalls.length).toBe(1);
    const args = ffmpegCalls[0][1] as string[];

    // Must contain -vf with subtitles filter
    const vfIdx = args.indexOf('-vf');
    expect(vfIdx).toBeGreaterThanOrEqual(0);
    const filterStr = args[vfIdx + 1];
    expect(filterStr).toContain('subtitles=');
    expect(filterStr).toContain(path.resolve(tmpSrt));
    expect(filterStr).toContain('Noto Sans JP');

    // Must NOT contain -c:s mov_text
    expect(args).not.toContain('mov_text');
  });

  it('escapes special characters in SRT path for burn mode', async () => {
    // Create a file with special chars in name
    const specialSrt = path.join(dir, "sub's file.srt");
    fs.writeFileSync(specialSrt, 'fake srt');
    const output = path.join(dir, 'out_special.mp4');

    await handleSubtitle({
      video: tmpVideo,
      srt: specialSrt,
      burn: true,
      output,
    });

    const ffmpegCalls = mockedExec.mock.calls.filter(
      (c) => c[0] === 'ffmpeg',
    );
    const args = ffmpegCalls[0][1] as string[];
    const vfIdx = args.indexOf('-vf');
    const filterStr = args[vfIdx + 1];
    // The apostrophe in the path should be escaped
    expect(filterStr).toContain("\\'");
    // The filter should still contain Noto Sans JP
    expect(filterStr).toContain('Noto Sans JP');
  });
});

describe('handleSubtitle - soft subs (default)', () => {
  it('passes -c:s mov_text in args when burn is not set', async () => {
    const output = path.join(dir, 'out_soft.mp4');

    const result = await handleSubtitle({
      video: tmpVideo,
      srt: tmpSrt,
      output,
    });

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe(output);

    const ffmpegCalls = mockedExec.mock.calls.filter(
      (c) => c[0] === 'ffmpeg',
    );
    expect(ffmpegCalls.length).toBe(1);
    const args = ffmpegCalls[0][1] as string[];

    // Soft subs: -c:s mov_text
    expect(args).toContain('-c:s');
    expect(args).toContain('mov_text');

    // Must NOT contain -vf subtitles filter
    expect(args).not.toContain('-vf');
  });

  it('passes -c:s mov_text in args when burn=false', async () => {
    const output = path.join(dir, 'out_soft2.mp4');

    await handleSubtitle({
      video: tmpVideo,
      srt: tmpSrt,
      burn: false,
      output,
    });

    const ffmpegCalls = mockedExec.mock.calls.filter(
      (c) => c[0] === 'ffmpeg',
    );
    const args = ffmpegCalls[0][1] as string[];
    expect(args).toContain('mov_text');
  });
});

describe('handleSubtitle - default output name', () => {
  it('generates out_subtitle_<timestamp>.mp4 when no output specified', async () => {
    const result = await handleSubtitle({
      video: tmpVideo,
      srt: tmpSrt,
    });

    expect(result.output_path).toMatch(/out_subtitle_\d+\.mp4$/);
  });
});

describe('handleSubtitle - output file collision', () => {
  it('errors when output file exists without force', async () => {
    const output = path.join(dir, 'existing.mp4');
    fs.writeFileSync(output, 'pre-existing');

    await expect(
      handleSubtitle({
        video: tmpVideo,
        srt: tmpSrt,
        output,
      }),
    ).rejects.toThrow(/already exists|overwrite/i);
  });

  it('allows overwrite with force=true and passes -y to ffmpeg', async () => {
    const output = path.join(dir, 'existing2.mp4');
    fs.writeFileSync(output, 'pre-existing');

    const result = await handleSubtitle({
      video: tmpVideo,
      srt: tmpSrt,
      output,
      force: true,
    });

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe(output);

    // Must pass -y to ffmpeg when force is true.
    const ffmpegCalls = mockedExec.mock.calls.filter(
      (c) => c[0] === 'ffmpeg',
    );
    const args = ffmpegCalls[0][1] as string[];
    expect(args).toContain('-y');
  });
});

describe('handleSubtitle - dependency failure', () => {
  it('propagates ensureDeps failure', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: ffmpeg'),
    );

    await expect(
      handleSubtitle({
        video: tmpVideo,
        srt: tmpSrt,
      }),
    ).rejects.toThrow(/ffmpeg/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });
});
