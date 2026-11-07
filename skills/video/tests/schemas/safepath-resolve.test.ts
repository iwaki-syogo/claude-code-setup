// Tests for safePathZ resolve-based validation ([SEC-M2]).
//
// Verifies that path.resolve() post-validation rejects paths that would
// normalize into traversal sequences.

import { describe, it, expect } from 'vitest';
import { safePathSchema } from '../../src/schemas/index';

describe('safePathSchema — resolve post-validation', () => {
  it('accepts a simple absolute path', () => {
    expect(() => safePathSchema.parse('/tmp/video.mp4')).not.toThrow();
  });

  it('accepts a relative path within CWD', () => {
    expect(() => safePathSchema.parse('video.mp4')).not.toThrow();
  });

  it('accepts nested relative path', () => {
    expect(() => safePathSchema.parse('subdir/video.mp4')).not.toThrow();
  });

  it('rejects `..` traversal at the start', () => {
    expect(() => safePathSchema.parse('../etc/passwd')).toThrow();
  });

  it('rejects `..` traversal in the middle', () => {
    expect(() => safePathSchema.parse('/tmp/foo/../../../etc/passwd')).toThrow();
  });

  it('rejects bare `..`', () => {
    expect(() => safePathSchema.parse('..')).toThrow();
  });

  it('accepts `/tmp` paths (allowed directory)', () => {
    expect(() =>
      safePathSchema.parse('/tmp/claude-video/test/frame.jpg'),
    ).not.toThrow();
  });

  it('rejects paths with null bytes', () => {
    expect(() => safePathSchema.parse('/tmp/evil\x00.mp4')).toThrow();
  });

  it('rejects paths with control characters', () => {
    expect(() => safePathSchema.parse('/tmp/evil\x07.mp4')).toThrow();
  });
});
