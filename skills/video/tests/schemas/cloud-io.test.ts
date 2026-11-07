import { describe, it, expect } from 'vitest';
import {
  fetchInputSchema,
  uploadInputSchema,
} from '../../src/schemas/index';

describe('fetchInputSchema', () => {
  it('accepts a valid YouTube URL', () => {
    expect(() =>
      fetchInputSchema.parse({ url: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ' }),
    ).not.toThrow();
  });

  it('rejects an invalid URL', () => {
    expect(() => fetchInputSchema.parse({ url: 'not-a-url' })).toThrow();
  });

  it('accepts output option with safe path', () => {
    expect(() =>
      fetchInputSchema.parse({
        url: 'https://www.youtube.com/watch?v=abc',
        output: '/tmp/output.mp4',
      }),
    ).not.toThrow();
  });

  it('rejects path traversal in output', () => {
    expect(() =>
      fetchInputSchema.parse({
        url: 'https://www.youtube.com/watch?v=abc',
        output: '../../../etc/passwd',
      }),
    ).toThrow();
  });
});

describe('uploadInputSchema', () => {
  it('accepts valid s3:// destination with path', () => {
    const result = uploadInputSchema.parse({
      path: '/tmp/video.mp4',
      destination: 's3://my-bucket/uploads/video.mp4',
    });
    expect(result.path).toBe('/tmp/video.mp4');
    expect(result.destination).toBe('s3://my-bucket/uploads/video.mp4');
  });

  it('accepts valid drive: destination with path', () => {
    const result = uploadInputSchema.parse({
      path: '/tmp/video.mp4',
      destination: 'drive:uploads/video.mp4',
    });
    expect(result.destination).toBe('drive:uploads/video.mp4');
  });

  it('rejects invalid (empty) destination', () => {
    expect(() =>
      uploadInputSchema.parse({ path: '/tmp/video.mp4', destination: '' }),
    ).toThrow();
  });

  it('defaults public to false', () => {
    const result = uploadInputSchema.parse({
      path: '/tmp/video.mp4',
      destination: 's3://bucket/key',
    });
    expect(result.public).toBe(false);
  });
});
