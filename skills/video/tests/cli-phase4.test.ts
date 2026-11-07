// Additional CLI router tests for Phase 4 commands (fetch, upload).
// Complements tests/cli.test.ts (Phase 1) and tests/cli-phase3.test.ts (Phase 3).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// ---------- mocks for Phase 4 commands ------------------------------------

const fetchHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'fetch',
}));
const uploadHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'upload',
}));

// Mock all existing commands to avoid side effects
vi.mock('../src/commands/info.js', () => ({
  handleInfo: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/frames.js', () => ({
  handleFrames: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/transcribe.js', () => ({
  runTranscribe: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/understand.js', () => ({
  runUnderstand: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/cut.js', () => ({
  handleCut: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/concat.js', () => ({
  handleConcat: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/subtitle.js', () => ({
  handleSubtitle: vi.fn(async () => ({ status: 'ok' })),
}));
vi.mock('../src/commands/speed.js', () => ({
  handleSpeed: vi.fn(async () => ({ status: 'ok' })),
}));

// Mock Phase 4 commands
vi.mock('../src/commands/fetch.js', () => ({
  handleFetch: (...args: unknown[]) => fetchHandler(...args),
}));
vi.mock('../src/commands/upload.js', () => ({
  handleUpload: (...args: unknown[]) => uploadHandler(...args),
}));

// ---------- import under test ---------------------------------------------

import { runCli } from '../src/cli.js';

// ---------- scaffolding ----------------------------------------------------

let stdoutChunks: string[] = [];
let stderrChunks: string[] = [];
let writeSpy: ReturnType<typeof vi.spyOn>;
let errSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  stdoutChunks = [];
  stderrChunks = [];
  writeSpy = vi
    .spyOn(process.stdout, 'write')
    .mockImplementation((chunk: unknown) => {
      stdoutChunks.push(typeof chunk === 'string' ? chunk : String(chunk));
      return true;
    });
  errSpy = vi
    .spyOn(process.stderr, 'write')
    .mockImplementation((chunk: unknown) => {
      stderrChunks.push(typeof chunk === 'string' ? chunk : String(chunk));
      return true;
    });
});

afterEach(() => {
  writeSpy.mockRestore();
  errSpy.mockRestore();
  vi.clearAllMocks();
});

function stdoutText(): string {
  return stdoutChunks.join('');
}
function stderrText(): string {
  return stderrChunks.join('');
}

// ---------- tests ----------------------------------------------------------

describe('runCli — Phase 4 dispatch', () => {
  it('routes `fetch` to handleFetch with parsed JSON payload', async () => {
    const payload = { url: 'https://www.youtube.com/watch?v=abc123' };
    const code = await runCli(['fetch', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(fetchHandler).toHaveBeenCalledTimes(1);
    expect(fetchHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `upload` to handleUpload with parsed JSON payload', async () => {
    const payload = { path: '/tmp/video.mp4', destination: 's3://bucket/key' };
    const code = await runCli(['upload', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(uploadHandler).toHaveBeenCalledTimes(1);
    expect(uploadHandler.mock.calls[0][0]).toEqual(payload);
  });
});

describe('runCli — help includes Phase 4 commands', () => {
  it('--help lists fetch and upload subcommand names', async () => {
    const code = await runCli(['--help']);
    expect(code).toBe(0);
    const out = stdoutText() + stderrText();
    expect(out).toMatch(/fetch/);
    expect(out).toMatch(/upload/);
  });
});
