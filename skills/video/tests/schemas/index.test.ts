import { describe, it, expect } from 'vitest';
import {
  infoInputSchema,
  framesInputSchema,
  transcribeInputSchema,
  understandInputSchema,
  safePathSchema,
} from '../../src/schemas/index';

describe('infoInputSchema', () => {
  it('accepts a valid path', () => {
    expect(() => infoInputSchema.parse({ path: '/tmp/video.mp4' })).not.toThrow();
  });

  it('rejects missing path', () => {
    expect(() => infoInputSchema.parse({})).toThrow();
  });

  it('rejects non-string path', () => {
    expect(() => infoInputSchema.parse({ path: 123 })).toThrow();
  });
});

describe('framesInputSchema', () => {
  it('accepts every alone', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', every: 2 }),
    ).not.toThrow();
  });

  it('accepts count alone', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', count: 5 }),
    ).not.toThrow();
  });

  it('accepts maxFrames alone', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', maxFrames: 10 }),
    ).not.toThrow();
  });

  it('rejects combining every and count (mutually exclusive)', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', every: 2, count: 5 }),
    ).toThrow();
  });

  it('accepts combining every and maxFrames (maxFrames is a cap)', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', every: 2, maxFrames: 10 }),
    ).not.toThrow();
  });

  it('accepts combining count and maxFrames (maxFrames is a cap)', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', count: 5, maxFrames: 10 }),
    ).not.toThrow();
  });

  it('rejects negative every', () => {
    expect(() =>
      framesInputSchema.parse({ path: '/tmp/v.mp4', every: -1 }),
    ).toThrow();
  });
});

describe('transcribeInputSchema', () => {
  it('accepts path alone', () => {
    expect(() =>
      transcribeInputSchema.parse({ path: '/tmp/v.mp4' }),
    ).not.toThrow();
  });

  it('accepts lang, format, and model', () => {
    expect(() =>
      transcribeInputSchema.parse({
        path: '/tmp/v.mp4',
        lang: 'ja',
        format: 'srt',
        model: 'base',
      }),
    ).not.toThrow();
  });

  it('rejects an invalid format value', () => {
    expect(() =>
      transcribeInputSchema.parse({ path: '/tmp/v.mp4', format: 'docx' }),
    ).toThrow();
  });
});

describe('understandInputSchema', () => {
  it('accepts path with maxFrames', () => {
    expect(() =>
      understandInputSchema.parse({ path: '/tmp/v.mp4', maxFrames: 8 }),
    ).not.toThrow();
  });

  it('rejects non-integer maxFrames', () => {
    expect(() =>
      understandInputSchema.parse({ path: '/tmp/v.mp4', maxFrames: 1.5 }),
    ).toThrow();
  });

  it('rejects negative maxFrames', () => {
    expect(() =>
      understandInputSchema.parse({ path: '/tmp/v.mp4', maxFrames: -1 }),
    ).toThrow();
  });
});

describe('safePathSchema', () => {
  it('accepts a normal absolute path', () => {
    expect(() => safePathSchema.parse('/tmp/video.mp4')).not.toThrow();
  });

  it('rejects paths containing a null byte', () => {
    expect(() => safePathSchema.parse('/tmp/evil\u0000.mp4')).toThrow();
  });

  it('rejects paths containing control characters', () => {
    expect(() => safePathSchema.parse('/tmp/bad\u0007name.mp4')).toThrow();
  });

  it('rejects paths containing `..` traversal segments', () => {
    expect(() => safePathSchema.parse('/tmp/../etc/passwd')).toThrow();
  });

  it('rejects `..` as a path component even when not at the start', () => {
    expect(() => safePathSchema.parse('/tmp/foo/../bar')).toThrow();
  });
});
