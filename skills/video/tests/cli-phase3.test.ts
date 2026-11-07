// Additional CLI router tests for Phase 3 commands (cut, concat, subtitle, speed).
// Complements tests/cli.test.ts which covers Phase 1 commands.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// ---------- mocks for Phase 3 commands ------------------------------------

const cutHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'cut',
}));
const concatHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'concat',
}));
const subtitleHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'subtitle',
}));
const speedHandler = vi.fn(async (_input: unknown) => ({
  status: 'ok' as const,
  kind: 'speed',
}));

// Mock Phase 1 commands to avoid side effects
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

// Mock Phase 3 commands
vi.mock('../src/commands/cut.js', () => ({
  handleCut: (...args: unknown[]) => cutHandler(...args),
}));
vi.mock('../src/commands/concat.js', () => ({
  handleConcat: (...args: unknown[]) => concatHandler(...args),
}));
vi.mock('../src/commands/subtitle.js', () => ({
  handleSubtitle: (...args: unknown[]) => subtitleHandler(...args),
}));
vi.mock('../src/commands/speed.js', () => ({
  handleSpeed: (...args: unknown[]) => speedHandler(...args),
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

describe('runCli — Phase 3 dispatch', () => {
  it('routes `cut` to handleCut with parsed JSON payload', async () => {
    const payload = { path: '/tmp/x.mp4', from: '00:01:00', to: '00:02:00' };
    const code = await runCli(['cut', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(cutHandler).toHaveBeenCalledTimes(1);
    expect(cutHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `concat` to handleConcat', async () => {
    const payload = { files: ['/tmp/a.mp4', '/tmp/b.mp4'] };
    const code = await runCli(['concat', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(concatHandler).toHaveBeenCalledTimes(1);
    expect(concatHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `subtitle` to handleSubtitle', async () => {
    const payload = { video: '/tmp/x.mp4', srt: '/tmp/x.srt' };
    const code = await runCli(['subtitle', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(subtitleHandler).toHaveBeenCalledTimes(1);
    expect(subtitleHandler.mock.calls[0][0]).toEqual(payload);
  });

  it('routes `speed` to handleSpeed', async () => {
    const payload = { path: '/tmp/x.mp4', rate: 1.5 };
    const code = await runCli(['speed', JSON.stringify(payload)]);
    expect(code).toBe(0);
    expect(speedHandler).toHaveBeenCalledTimes(1);
    expect(speedHandler.mock.calls[0][0]).toEqual(payload);
  });
});

describe('runCli — help includes Phase 3 commands', () => {
  it('--help lists all 8 subcommand names', async () => {
    const code = await runCli(['--help']);
    expect(code).toBe(0);
    const out = stdoutText() + stderrText();
    // Phase 1
    expect(out).toMatch(/info/);
    expect(out).toMatch(/extract-frames/);
    expect(out).toMatch(/transcribe/);
    expect(out).toMatch(/understand/);
    // Phase 3
    expect(out).toMatch(/cut/);
    expect(out).toMatch(/concat/);
    expect(out).toMatch(/subtitle/);
    expect(out).toMatch(/speed/);
  });
});
