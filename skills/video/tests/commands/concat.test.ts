import { describe, it, expect, vi, beforeEach } from 'vitest';

// ---- Mocks ----------------------------------------------------------------

vi.mock('../../src/lib/exec', () => ({ exec: vi.fn() }));
vi.mock('../../src/lib/deps', () => ({
  ensureDeps: vi.fn(async (bins: ReadonlyArray<string>) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  }),
}));
vi.mock('../../src/lib/tmpdir', () => ({
  createSessionTmpdir: vi.fn(async () => ({
    path: '/tmp/claude-video/mock-session',
    cleanup: vi.fn(),
  })),
}));

// Mock fs.existsSync for file existence checks and fs/promises.writeFile for filelist.txt.
const existsSyncMock = vi.fn();
vi.mock('node:fs', async () => {
  const actual = await vi.importActual<typeof import('node:fs')>('node:fs');
  return {
    ...actual,
    default: { ...actual, existsSync: (...args: unknown[]) => existsSyncMock(...args) },
    existsSync: (...args: unknown[]) => existsSyncMock(...args),
  };
});

const writeFileMock = vi.fn();
vi.mock('node:fs/promises', async () => {
  const actual = await vi.importActual<typeof import('node:fs/promises')>(
    'node:fs/promises',
  );
  return {
    ...actual,
    default: { ...actual, writeFile: (...args: unknown[]) => writeFileMock(...args) },
    writeFile: (...args: unknown[]) => writeFileMock(...args),
  };
});

// Must be imported AFTER vi.mock calls.
import { handleConcat, type ConcatResult } from '../../src/commands/concat';
import { exec } from '../../src/lib/exec';
import { ensureDeps } from '../../src/lib/deps';
import { createSessionTmpdir } from '../../src/lib/tmpdir';

const mockedExec = vi.mocked(exec);
const mockedEnsureDeps = vi.mocked(ensureDeps);
const mockedCreateSessionTmpdir = vi.mocked(createSessionTmpdir);

// ---- Helpers --------------------------------------------------------------

// Ffprobe JSON for a standard 1920x1080 30fps 48kHz file.
function makeProbeJson(opts?: {
  width?: number;
  height?: number;
  fps?: string;
  sampleRate?: string;
  duration?: string;
}) {
  const w = opts?.width ?? 1920;
  const h = opts?.height ?? 1080;
  const fps = opts?.fps ?? '30/1';
  const sr = opts?.sampleRate ?? '48000';
  const dur = opts?.duration ?? '10.0';
  return {
    streams: [
      { codec_type: 'video', width: w, height: h, r_frame_rate: fps },
      { codec_type: 'audio', sample_rate: sr },
    ],
    format: { duration: dur },
  };
}

// Set up exec mock to return probe data per file, then succeed for ffmpeg.
function setupMatchingFiles(
  _files: string[],
  probeOpts?: Parameters<typeof makeProbeJson>[0],
) {
  const probeJson = makeProbeJson(probeOpts);
  mockedExec.mockImplementation(async (cmd: string) => {
    if (cmd === 'ffprobe') {
      return { stdout: JSON.stringify(probeJson), stderr: '', code: 0 };
    }
    if (cmd === 'ffmpeg') {
      return { stdout: '', stderr: '', code: 0 };
    }
    throw new Error(`unexpected exec: ${cmd}`);
  });
}

function setupMismatchedFiles(_files: string[]) {
  const probes = [
    makeProbeJson({ width: 1920, height: 1080, fps: '30/1', sampleRate: '48000', duration: '10.0' }),
    makeProbeJson({ width: 1280, height: 720, fps: '24/1', sampleRate: '44100', duration: '5.0' }),
  ];
  let probeIdx = 0;
  mockedExec.mockImplementation(async (cmd: string) => {
    if (cmd === 'ffprobe') {
      const json = probes[probeIdx % probes.length];
      probeIdx++;
      return { stdout: JSON.stringify(json), stderr: '', code: 0 };
    }
    if (cmd === 'ffmpeg') {
      return { stdout: '', stderr: '', code: 0 };
    }
    throw new Error(`unexpected exec: ${cmd}`);
  });
}

interface ExecCall {
  cmd: string;
  args: string[];
}

function recordedExecCalls(): ExecCall[] {
  return mockedExec.mock.calls.map((c) => ({
    cmd: c[0] as string,
    args: (c[1] as string[]) ?? [],
  }));
}

// ---- Setup ----------------------------------------------------------------

beforeEach(() => {
  mockedExec.mockReset();
  mockedEnsureDeps.mockReset();
  mockedCreateSessionTmpdir.mockReset();
  existsSyncMock.mockReset();
  writeFileMock.mockReset();

  mockedEnsureDeps.mockImplementation(async (bins: ReadonlyArray<string>) => {
    const resolved: Record<string, string> = {};
    for (const b of bins) resolved[b] = b;
    return resolved;
  });
  mockedCreateSessionTmpdir.mockResolvedValue({
    path: '/tmp/claude-video/mock-session',
    cleanup: vi.fn(),
  });
  // By default, input files exist but generated output does not.
  existsSyncMock.mockImplementation((p: string) => {
    if (typeof p === 'string' && p.includes('out_concat_')) return false;
    return true;
  });
  writeFileMock.mockResolvedValue(undefined);
});

// ---- Tests ----------------------------------------------------------------

describe('handleConcat — input validation', () => {
  it('rejects invalid input (less than 2 files)', async () => {
    await expect(handleConcat({ files: ['/a.mp4'] })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects empty files array', async () => {
    await expect(handleConcat({ files: [] })).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal in files', async () => {
    await expect(
      handleConcat({ files: ['/a.mp4', '../evil.mp4'] }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('rejects path traversal in output', async () => {
    await expect(
      handleConcat({ files: ['/a.mp4', '/b.mp4'], output: '../evil.mp4' }),
    ).rejects.toThrow();
    expect(mockedExec).not.toHaveBeenCalled();
  });

  it('throws when any input file not found', async () => {
    existsSyncMock.mockImplementation((p: string) => p !== '/missing.mp4');
    await expect(
      handleConcat({ files: ['/a.mp4', '/missing.mp4'] }),
    ).rejects.toThrow(/not found/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });
});

describe('handleConcat — happy path (matching properties)', () => {
  it('uses concat demuxer with -f concat and -c copy', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMatchingFiles(files);

    const result = await handleConcat({ files }) as ConcatResult;

    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBe(20); // 10 + 10
    expect(result.warnings).toEqual([]);

    // Verify filelist.txt was written to tmpdir.
    expect(writeFileMock).toHaveBeenCalledTimes(1);
    const [filelistPath, filelistContent] = writeFileMock.mock.calls[0];
    expect(filelistPath).toContain('/tmp/claude-video/mock-session');
    expect(filelistPath).toContain('filelist.txt');
    expect(filelistContent).toContain("file '/videos/a.mp4'");
    expect(filelistContent).toContain("file '/videos/b.mp4'");

    // Verify ffmpeg was called with concat demuxer args.
    const ffmpegCalls = recordedExecCalls().filter((c) => c.cmd === 'ffmpeg');
    expect(ffmpegCalls).toHaveLength(1);
    const ffmpegArgs = ffmpegCalls[0].args;
    expect(ffmpegArgs).toContain('-f');
    expect(ffmpegArgs).toContain('concat');
    expect(ffmpegArgs).toContain('-safe');
    expect(ffmpegArgs).toContain('0');
    expect(ffmpegArgs).toContain('-c');
    expect(ffmpegArgs).toContain('copy');
    expect(ffmpegArgs).toContain('-nostdin');
  });
});

describe('handleConcat — happy path (mismatched properties)', () => {
  it('uses filter_complex to normalize to first file properties', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMismatchedFiles(files);

    const result = await handleConcat({ files }) as ConcatResult;

    expect(result.status).toBe('ok');
    expect(result.duration_sec).toBe(15); // 10 + 5
    expect(result.warnings.length).toBeGreaterThan(0);

    // Verify ffmpeg was called with filter_complex, not concat demuxer.
    const ffmpegCalls = recordedExecCalls().filter((c) => c.cmd === 'ffmpeg');
    expect(ffmpegCalls).toHaveLength(1);
    const ffmpegArgs = ffmpegCalls[0].args;
    expect(ffmpegArgs).toContain('-filter_complex');
    expect(ffmpegArgs).not.toContain('-f');
    // filter_complex should reference scale and fps for normalization.
    const filterIdx = ffmpegArgs.indexOf('-filter_complex');
    const filterStr = ffmpegArgs[filterIdx + 1];
    expect(filterStr).toContain('scale=1920:1080');
    expect(filterStr).toContain('fps=30');
    expect(filterStr).toContain('concat=n=2');
    // Should map output streams.
    expect(ffmpegArgs).toContain('-map');
    expect(ffmpegArgs.some((a) => a.includes('[outv]'))).toBe(true);
    expect(ffmpegArgs.some((a) => a.includes('[outa]'))).toBe(true);
    // No filelist should be written for filter_complex path.
    expect(writeFileMock).not.toHaveBeenCalled();
  });
});

describe('handleConcat — default output name', () => {
  it('generates default output with out_concat_ prefix and .mp4 extension', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMatchingFiles(files);

    // Mock output file does not exist yet.
    existsSyncMock.mockImplementation((p: string) => {
      // Input files exist, output does not.
      if (files.includes(p)) return true;
      return false;
    });

    const result = await handleConcat({ files }) as ConcatResult;

    expect(result.output_path).toMatch(/out_concat_\d+\.mp4$/);
  });
});

describe('handleConcat — output exists without force', () => {
  it('throws when output file already exists and force is not set', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMatchingFiles(files);

    // All files (including output) exist.
    existsSyncMock.mockReturnValue(true);

    await expect(
      handleConcat({ files, output: '/output/existing.mp4' }),
    ).rejects.toThrow(/exist|overwrite/i);
  });

  it('allows overwrite with force=true', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMatchingFiles(files);

    existsSyncMock.mockReturnValue(true);

    const result = await handleConcat({
      files,
      output: '/output/existing.mp4',
      force: true,
    }) as ConcatResult;

    expect(result.status).toBe('ok');
    expect(result.output_path).toBe('/output/existing.mp4');

    // ffmpeg should be called with -y for force overwrite.
    const ffmpegCalls = recordedExecCalls().filter((c) => c.cmd === 'ffmpeg');
    expect(ffmpegCalls[0].args).toContain('-y');
  });
});

describe('handleConcat — ensureDeps failure', () => {
  it('propagates ensureDeps failure without calling exec', async () => {
    mockedEnsureDeps.mockRejectedValueOnce(
      new Error('Missing required binaries: ffmpeg'),
    );

    await expect(
      handleConcat({ files: ['/a.mp4', '/b.mp4'] }),
    ).rejects.toThrow(/ffmpeg/i);
    expect(mockedExec).not.toHaveBeenCalled();
  });
});

describe('handleConcat — duration computation', () => {
  it('computes total duration correctly by summing individual durations', async () => {
    const probes = [
      makeProbeJson({ duration: '12.5' }),
      makeProbeJson({ duration: '7.5' }),
      makeProbeJson({ duration: '5.0' }),
    ];
    let probeIdx = 0;
    mockedExec.mockImplementation(async (cmd: string) => {
      if (cmd === 'ffprobe') {
        const json = probes[probeIdx++];
        return { stdout: JSON.stringify(json), stderr: '', code: 0 };
      }
      if (cmd === 'ffmpeg') {
        return { stdout: '', stderr: '', code: 0 };
      }
      throw new Error(`unexpected exec: ${cmd}`);
    });

    const result = await handleConcat({
      files: ['/a.mp4', '/b.mp4', '/c.mp4'],
    }) as ConcatResult;

    expect(result.duration_sec).toBe(25); // 12.5 + 7.5 + 5.0
  });
});

describe('handleConcat — safe exec contract (shell:false)', () => {
  it('passes ffmpeg/ffprobe as command with args array, never a shell string', async () => {
    const files = ['/videos/a.mp4', '/videos/b.mp4'];
    setupMatchingFiles(files);

    await handleConcat({ files });

    const calls = recordedExecCalls();
    for (const call of calls) {
      expect(call.cmd === 'ffmpeg' || call.cmd === 'ffprobe').toBe(true);
      expect(call.cmd).not.toMatch(/\s/);
      expect(Array.isArray(call.args)).toBe(true);
      for (const a of call.args) {
        expect(typeof a).toBe('string');
      }
    }
  });
});
