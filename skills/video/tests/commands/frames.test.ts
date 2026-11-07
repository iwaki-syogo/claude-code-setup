import { describe, it, expect, vi, beforeEach } from 'vitest';

// ---- Mocks ----------------------------------------------------------------
// `handleFrames` is expected to import from these modules. The tests stub
// them so no real ffmpeg/ffprobe/disk/tmpdir operations run.

const execMock = vi.fn();
vi.mock('../../src/lib/exec', () => ({
  exec: (...args: unknown[]) => execMock(...args),
}));

const createSessionTmpdirMock = vi.fn();
vi.mock('../../src/lib/tmpdir', () => ({
  createSessionTmpdir: (...args: unknown[]) => createSessionTmpdirMock(...args),
}));

const ensureFreeSpaceMock = vi.fn();
const getFreeSpaceMock = vi.fn();
vi.mock('../../src/lib/disk', () => ({
  ensureFreeSpace: (...args: unknown[]) => ensureFreeSpaceMock(...args),
  getFreeSpace: (...args: unknown[]) => getFreeSpaceMock(...args),
}));

const ensureDepsMock = vi.fn();
vi.mock('../../src/lib/deps', () => ({
  ensureDeps: (...args: unknown[]) => ensureDepsMock(...args),
}));

// fs.promises.stat is used to verify the input file exists. We stub it so we
// can return "not found" or a fake stat object without touching the real FS.
const statMock = vi.fn();
vi.mock('node:fs/promises', async () => {
  const actual = await vi.importActual<typeof import('node:fs/promises')>(
    'node:fs/promises',
  );
  return {
    ...actual,
    default: { ...actual, stat: (...args: unknown[]) => statMock(...args) },
    stat: (...args: unknown[]) => statMock(...args),
  };
});

// Must be imported AFTER vi.mock calls.
import { handleFrames } from '../../src/commands/frames';

// ---- Helpers --------------------------------------------------------------

interface ExecCall {
  cmd: string;
  args: string[];
}

function recordedExecCalls(): ExecCall[] {
  return execMock.mock.calls.map((c) => ({
    cmd: c[0] as string,
    args: (c[1] as string[]) ?? [],
  }));
}

function setDurationSeconds(sec: number) {
  // ffprobe duration query returns "<seconds>\n" on stdout.
  // ffmpeg extraction call resolves with empty stdout/stderr.
  execMock.mockImplementation((cmd: string) => {
    if (cmd === 'ffprobe') {
      return Promise.resolve({ stdout: `${sec}\n`, stderr: '', code: 0 });
    }
    if (cmd === 'ffmpeg') {
      return Promise.resolve({ stdout: '', stderr: '', code: 0 });
    }
    return Promise.reject(new Error(`unexpected exec: ${cmd}`));
  });
}

beforeEach(() => {
  execMock.mockReset();
  createSessionTmpdirMock.mockReset();
  ensureFreeSpaceMock.mockReset();
  getFreeSpaceMock.mockReset();
  ensureDepsMock.mockReset();
  statMock.mockReset();

  createSessionTmpdirMock.mockResolvedValue({
    path: '/tmp/claude-video/test-session',
    cleanup: vi.fn().mockResolvedValue(undefined),
  });
  ensureFreeSpaceMock.mockResolvedValue(undefined);
  getFreeSpaceMock.mockResolvedValue(10n ** 12n);
  ensureDepsMock.mockImplementation(async (bins: string[]) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  });
  statMock.mockResolvedValue({ isFile: () => true, size: 1024 * 1024 });
});

// ---- Input validation -----------------------------------------------------

// Helper: assert the promise rejects with an error that is NOT a bare
// "not implemented" stub error. This distinguishes real validation failures
// from the TDD stub.
async function expectRejectsWithRealError(
  p: Promise<unknown>,
): Promise<void> {
  let caught: unknown;
  try {
    await p;
  } catch (e) {
    caught = e;
  }
  expect(caught, 'expected promise to reject').toBeInstanceOf(Error);
  const msg = (caught as Error).message;
  expect(msg).not.toMatch(/not implemented/i);
}

describe('handleFrames — input validation', () => {
  beforeEach(() => {
    // Ensure exec is never called during input validation.
    execMock.mockImplementation(() => {
      throw new Error('exec should not be called for invalid input');
    });
  });

  it('rejects when `every` and `count` are both given (mutually exclusive)', async () => {
    await expectRejectsWithRealError(
      handleFrames({ path: '/videos/a.mp4', every: 10, count: 5 }),
    );
    expect(execMock).not.toHaveBeenCalled();
  });

  it('accepts `every` and `maxFrames` together (maxFrames is a cap)', async () => {
    setDurationSeconds(600);
    const result = (await handleFrames({
      path: '/videos/a.mp4',
      every: 10,
      maxFrames: 30,
    })) as { frames: string[] };
    expect(result.frames.length).toBeLessThanOrEqual(30);
  });

  it('accepts `count` and `maxFrames` together (maxFrames is a cap)', async () => {
    setDurationSeconds(30);
    const result = (await handleFrames({
      path: '/videos/a.mp4',
      count: 5,
      maxFrames: 30,
    })) as { frames: string[] };
    expect(result.frames.length).toBeLessThanOrEqual(5);
  });

  it('rejects schema violations (non-positive count)', async () => {
    await expectRejectsWithRealError(
      handleFrames({ path: '/videos/a.mp4', count: 0 }),
    );
    expect(execMock).not.toHaveBeenCalled();
  });

  it('rejects path traversal segments via safePath', async () => {
    await expectRejectsWithRealError(
      handleFrames({ path: '/videos/../etc/passwd' }),
    );
    expect(execMock).not.toHaveBeenCalled();
  });

  it('rejects when input path does not exist', async () => {
    execMock.mockReset(); // allow ffprobe/ffmpeg mock in case impl gets that far
    const err = Object.assign(new Error('ENOENT'), { code: 'ENOENT' });
    statMock.mockRejectedValueOnce(err);
    await expectRejectsWithRealError(
      handleFrames({ path: '/videos/missing.mp4' }),
    );
    expect(execMock).not.toHaveBeenCalled();
  });
});

// ---- Happy-path: count -----------------------------------------------------

describe('handleFrames — count mode', () => {
  it('duration=30 count=5 → 6s interval, 5 frames extracted via ffmpeg', async () => {
    setDurationSeconds(30);

    const result = (await handleFrames({
      path: '/videos/a.mp4',
      count: 5,
    })) as {
      status: string;
      output_path: string;
      duration_sec: number;
      warnings: string[];
      frames: string[];
    };

    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBe(30);
    expect(result.output_path).toBe('/tmp/claude-video/test-session');
    expect(result.frames).toHaveLength(5);
    expect(result.warnings).toEqual([]);

    // tmpdir was created
    expect(createSessionTmpdirMock).toHaveBeenCalledTimes(1);
    // disk free space guard ran
    expect(ensureFreeSpaceMock).toHaveBeenCalled();

    const calls = recordedExecCalls();
    // ffprobe first, then ffmpeg
    expect(calls[0].cmd).toBe('ffprobe');
    expect(Array.isArray(calls[0].args)).toBe(true);
    // ffprobe should target the input path
    expect(calls[0].args).toContain('/videos/a.mp4');

    const ffmpegCall = calls.find((c) => c.cmd === 'ffmpeg');
    expect(ffmpegCall).toBeDefined();
    expect(Array.isArray(ffmpegCall!.args)).toBe(true);
    // ffmpeg invocation should reference the input path and the session dir
    expect(ffmpegCall!.args).toContain('/videos/a.mp4');
    expect(
      ffmpegCall!.args.some((a) => a.includes('/tmp/claude-video/test-session')),
    ).toBe(true);
    // 6-second interval should appear in the fps filter (e.g. fps=1/6).
    const joined = ffmpegCall!.args.join(' ');
    expect(joined).toMatch(/fps=1\/6/);
  });
});

// ---- Happy-path: every + maxFrames cap ------------------------------------

describe('handleFrames — every mode with maxFrames cap', () => {
  it('duration=600 every=10 → 60 frames capped at default maxFrames=60', async () => {
    setDurationSeconds(600);

    const result = (await handleFrames({
      path: '/videos/long.mp4',
      every: 10,
    })) as {
      status: string;
      duration_sec: number;
      warnings: string[];
      frames: string[];
    };

    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBe(600);
    // 600 / 10 = 60, default cap = 60 → exactly 60 frames
    expect(result.frames).toHaveLength(60);

    const calls = recordedExecCalls();
    const ffmpegCall = calls.find((c) => c.cmd === 'ffmpeg');
    expect(ffmpegCall).toBeDefined();
    // 10-second interval should be encoded into ffmpeg args
    expect(ffmpegCall!.args.join(' ')).toMatch(/1\/10|fps=1\/10|(\s|^)10(\s|$)/);
  });
});

// ---- Happy-path: default maxFrames cap ------------------------------------

describe('handleFrames — default maxFrames cap', () => {
  it('duration=60 no options → default cap 60 frames', async () => {
    setDurationSeconds(60);

    const result = (await handleFrames({ path: '/videos/short.mp4' })) as {
      status: string;
      duration_sec: number;
      frames: string[];
    };

    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBe(60);
    expect(result.frames.length).toBeLessThanOrEqual(60);
    expect(result.frames.length).toBeGreaterThan(0);

    const calls = recordedExecCalls();
    expect(calls.find((c) => c.cmd === 'ffprobe')).toBeDefined();
    expect(calls.find((c) => c.cmd === 'ffmpeg')).toBeDefined();
  });
});

// ---- shell:false indirect check -------------------------------------------

describe('handleFrames — safe exec contract (shell:false)', () => {
  it('passes ffmpeg/ffprobe as the command and the rest as an args array (never a shell string)', async () => {
    setDurationSeconds(30);
    await handleFrames({ path: '/videos/a.mp4', count: 3 });

    const calls = recordedExecCalls();
    for (const call of calls) {
      // command must be the bare binary name, not a shell string with spaces
      expect(call.cmd === 'ffmpeg' || call.cmd === 'ffprobe').toBe(true);
      expect(call.cmd).not.toMatch(/\s/);
      // args must be an array of strings
      expect(Array.isArray(call.args)).toBe(true);
      for (const a of call.args) {
        expect(typeof a).toBe('string');
      }
    }
  });
});

// ---- returned paths must exist ---------------------------------------------

describe('handleFrames — returned frame paths exist after return', () => {
  it('keeps the session dir on success so every returned frame path is readable', async () => {
    const fsReal = await vi.importActual<typeof import('node:fs/promises')>(
      'node:fs/promises',
    );
    const os = await import('node:os');
    const pathMod = await import('node:path');
    const dir = await fsReal.mkdtemp(pathMod.join(os.tmpdir(), 'frames-keep-'));
    const cleanup = vi.fn().mockResolvedValue(undefined);
    createSessionTmpdirMock.mockResolvedValue({ path: dir, cleanup });

    // Fake ffmpeg: write the frame files it would have produced.
    execMock.mockImplementation(async (cmd: string) => {
      if (cmd === 'ffprobe') return { stdout: '30\n', stderr: '', code: 0 };
      for (let i = 1; i <= 3; i++) {
        await fsReal.writeFile(
          pathMod.join(dir, `frame_${String(i).padStart(4, '0')}.jpg`),
          'x',
        );
      }
      return { stdout: '', stderr: '', code: 0 };
    });

    try {
      const result = await handleFrames({ path: '/videos/a.mp4', count: 3 });
      expect(cleanup).not.toHaveBeenCalled();
      expect(createSessionTmpdirMock).toHaveBeenCalledWith({ keep: true });
      expect(result.frames).toHaveLength(3);
      for (const f of result.frames) {
        await expect(fsReal.stat(f)).resolves.toBeDefined();
      }
    } finally {
      await fsReal.rm(dir, { recursive: true, force: true });
    }
  });

  it('removes the session dir when extraction fails', async () => {
    const cleanup = vi.fn().mockResolvedValue(undefined);
    createSessionTmpdirMock.mockResolvedValue({
      path: '/tmp/claude-video/test-session',
      cleanup,
    });
    execMock.mockRejectedValue(new Error('boom'));
    await expect(
      handleFrames({ path: '/videos/a.mp4', count: 3 }),
    ).rejects.toThrow('boom');
    expect(cleanup).toHaveBeenCalledTimes(1);
  });
});
