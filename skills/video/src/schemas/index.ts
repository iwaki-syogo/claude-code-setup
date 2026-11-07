// Input schemas for the video skill. Backed by zod but exposed through a
// small `Schema<T>` interface so callers don't need to depend on zod directly.

import * as path from 'node:path';
import { z, ZodError, type ZodType } from 'zod';

import { isAllowedUrl } from '../lib/url.js';
import { resolveToolForDestination } from '../lib/destination.js';

export interface Schema<T> {
  parse(input: unknown): T;
  safeParse(
    input: unknown,
  ): { success: true; data: T } | { success: false; error: Error };
}

function wrap<T>(zs: ZodType<T>): Schema<T> {
  return {
    parse: (input) => zs.parse(input),
    safeParse: (input) => {
      const r = zs.safeParse(input);
      if (r.success) return { success: true, data: r.data };
      return { success: false, error: r.error as unknown as Error };
    },
  };
}

// ---------- safePath ----------
// Rejects null byte, control characters (\x00-\x1f, \x7f), and `..` path segments.
const CONTROL_RE = /[\u0000-\u001f\u007f]/;
const safePathZ = z
  .string()
  .refine((s) => !CONTROL_RE.test(s), {
    message: 'path contains control characters or null byte',
  })
  .refine(
    (s) => {
      // Reject `..` as any path component.
      const parts = s.split('/');
      return !parts.includes('..');
    },
    { message: 'path contains `..` traversal segment' },
  )
  .refine(
    (s) => {
      // After path.resolve(), verify no `..` segments remain.
      // This catches cases where the raw string check passed but
      // path normalization re-introduces traversal (e.g. encoded forms).
      const resolved = path.resolve(s);
      const resolvedParts = resolved.split(path.sep);
      return !resolvedParts.includes('..');
    },
    { message: 'resolved path contains `..` traversal segment' },
  );

export const safePathSchema: Schema<string> = wrap(safePathZ);

// ---------- infoInput ----------
export interface InfoInput {
  path: string;
}
const infoInputZ = z.object({
  path: safePathZ.describe('path to the video file'),
});
export const infoInputSchema: Schema<InfoInput> = wrap(infoInputZ);

// ---------- framesInput ----------
export interface FramesInput {
  path: string;
  every?: number;
  count?: number;
  maxFrames?: number;
}
const framesInputZ = z
  .object({
    path: safePathZ,
    every: z.number().positive().optional(),
    count: z.number().int().positive().max(1000).optional(),
    maxFrames: z.number().int().positive().max(1000).optional(),
  })
  .superRefine((v, ctx) => {
    // `every` and `count` are mutually exclusive; `maxFrames` is always
    // allowed as an upper-bound cap that works with either mode.
    if (v.every !== undefined && v.count !== undefined) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: '`every` and `count` are mutually exclusive',
      });
    }
  });
export const framesInputSchema: Schema<FramesInput> = wrap(framesInputZ);

// ---------- transcribeInput ----------
export interface TranscribeInput {
  path: string;
  lang?: string;
  format?: 'txt' | 'srt' | 'vtt' | 'json';
  model?: string;
}
const transcribeInputZ = z.object({
  path: safePathZ,
  lang: z.string().optional(),
  format: z.enum(['txt', 'srt', 'vtt', 'json']).optional(),
  model: z.string().optional(),
});
export const transcribeInputSchema: Schema<TranscribeInput> =
  wrap(transcribeInputZ);

// ---------- understandInput ----------
export interface UnderstandInput {
  path: string;
  maxFrames?: number;
  lang?: string;
  model?: string;
}
const understandInputZ = z.object({
  path: safePathZ,
  maxFrames: z.number().int().positive().optional(),
  lang: z.string().optional(),
  model: z.string().optional(),
});
export const understandInputSchema: Schema<UnderstandInput> =
  wrap(understandInputZ);

// ---------- timestamp helper ----------
// Accepts HH:MM:SS or HH:MM:SS.mmm format.
const TIMESTAMP_RE = /^\d{1,2}:\d{2}:\d{2}(\.\d+)?$/;

/** Parse HH:MM:SS[.mmm] to total seconds. */
export function parseTimestamp(ts: string): number {
  const parts = ts.split(':');
  return Number(parts[0]) * 3600 + Number(parts[1]) * 60 + Number(parts[2]);
}

const timestampZ = z
  .string()
  .refine((s) => TIMESTAMP_RE.test(s), {
    message: 'must be HH:MM:SS or HH:MM:SS.mmm format',
  })
  .refine(
    (s) => {
      const parts = s.split(':');
      const mm = Number(parts[1]);
      const ss = Number(parts[2]);
      return mm >= 0 && mm <= 59 && ss >= 0 && ss < 60;
    },
    { message: 'minutes must be 0-59 and seconds must be 0-59' },
  );

// ---------- cutInput ----------
export interface CutInput {
  path: string;
  from: string;
  to: string;
  output?: string;
  force?: boolean;
}
const cutInputZ = z
  .object({
    path: safePathZ,
    from: timestampZ,
    to: timestampZ,
    output: safePathZ.optional(),
    force: z.boolean().optional(),
  })
  .superRefine((v, ctx) => {
    if (parseTimestamp(v.from) >= parseTimestamp(v.to)) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        message: '`from` must be earlier than `to`',
      });
    }
  });
export const cutInputSchema: Schema<CutInput> = wrap(cutInputZ);

// ---------- concatInput ----------
export interface ConcatInput {
  files: string[];
  output?: string;
  force?: boolean;
}
const concatInputZ = z.object({
  files: z.array(safePathZ).min(2, 'at least 2 files required'),
  output: safePathZ.optional(),
  force: z.boolean().optional(),
});
export const concatInputSchema: Schema<ConcatInput> = wrap(concatInputZ);

// ---------- subtitleInput ----------
export interface SubtitleInput {
  video: string;
  srt: string;
  burn?: boolean;
  output?: string;
  force?: boolean;
}
const subtitleInputZ = z.object({
  video: safePathZ,
  srt: safePathZ,
  burn: z.boolean().optional(),
  output: safePathZ.optional(),
  force: z.boolean().optional(),
});
export const subtitleInputSchema: Schema<SubtitleInput> = wrap(subtitleInputZ);

// ---------- speedInput ----------
export interface SpeedInput {
  path: string;
  rate: number;
  output?: string;
  force?: boolean;
}
const speedInputZ = z.object({
  path: safePathZ,
  rate: z.number().min(0.25).max(4.0),
  output: safePathZ.optional(),
  force: z.boolean().optional(),
});
export const speedInputSchema: Schema<SpeedInput> = wrap(speedInputZ);

// ---------- fetchInput ----------
export interface FetchInput {
  url: string;
  output?: string;
  force?: boolean;
}
// ---------- safeUrl ----------
// Validates URLs against an allowlist (YouTube, S3) and rejects private IPs.
// Accepts http/https URLs on the allowlist, and s3:// with bucket name validation.
const S3_BUCKET_RE = /^[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]$/;
const safeUrlZ = z
  .string()
  .refine(
    (s) => {
      // s3:// scheme: validate bucket name
      if (s.startsWith('s3://')) {
        const withoutScheme = s.slice(5);
        const slashIdx = withoutScheme.indexOf('/');
        const bucket = slashIdx === -1 ? withoutScheme : withoutScheme.slice(0, slashIdx);
        return S3_BUCKET_RE.test(bucket);
      }
      // http/https: delegate to allowlist + private IP check
      return isAllowedUrl(s);
    },
    { message: 'URL is not allowed (must be YouTube or S3, no private IPs)' },
  );

const fetchInputZ = z.object({
  url: safeUrlZ,
  output: safePathZ.optional(),
  force: z.boolean().optional(),
});
export const fetchInputSchema: Schema<FetchInput> = wrap(fetchInputZ);

// ---------- uploadInput ----------
export interface UploadInput {
  path: string;
  destination: string;
  public?: boolean;
}
// ---------- safeDestination ----------
// Validates upload destinations: s3://bucket/key or drive:path format only.
// [SEC-S2] For s3:// destinations, also validate bucket name format.
const safeDestinationZ = z
  .string()
  .min(1)
  .refine(
    (s) => {
      try {
        resolveToolForDestination(s);
        return true;
      } catch {
        return false;
      }
    },
    { message: 'destination must be s3://bucket/key or drive:path format' },
  )
  .refine(
    (s) => {
      if (!s.startsWith('s3://')) return true;
      const withoutScheme = s.slice(5);
      const slashIdx = withoutScheme.indexOf('/');
      const bucket = slashIdx === -1 ? withoutScheme : withoutScheme.slice(0, slashIdx);
      return S3_BUCKET_RE.test(bucket);
    },
    { message: 's3:// destination has an invalid bucket name' },
  );

const uploadInputZ = z.object({
  path: safePathZ,
  destination: safeDestinationZ,
  public: z.boolean().optional().default(false),
});
export const uploadInputSchema: Schema<UploadInput> = wrap(uploadInputZ);

// Re-export for convenience.
export { ZodError };
