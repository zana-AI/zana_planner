import { useEffect, useState, type MutableRefObject } from 'react';
import * as pdfjsLib from 'pdfjs-dist/legacy/build/pdf.mjs';
import pdfWorkerUrl from 'pdfjs-dist/legacy/build/pdf.worker.mjs?url';
import { apiClient } from '../../api/client';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface UsePdfDocumentOptions {
  pdfUrl: string;
  resumeRatioRef: MutableRefObject<number>;
  pendingScrollFractionRef: MutableRefObject<number | null>;
}

const clampRatio = (ratio: number) => Math.max(0, Math.min(1, ratio));

export function usePdfDocument({
  pdfUrl,
  resumeRatioRef,
  pendingScrollFractionRef,
}: UsePdfDocumentOptions) {
  const [pdfDoc, setPdfDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const [documentRendering, setDocumentRendering] = useState(false);
  const [documentFailed, setDocumentFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setPdfDoc(null);
    setPageCount(0);
    setPageNumber(1);
    setDocumentFailed(false);
    setDocumentRendering(Boolean(pdfUrl));
    if (!pdfUrl) return;

    // API file URLs are stable and support byte ranges. Signed storage URLs
    // expire, so stream those in one request for the entire reading session.
    const localFile = pdfUrl.startsWith('/api/');
    const task = pdfjsLib.getDocument({
      url: pdfUrl,
      httpHeaders: apiClient.contentFileHeaders(pdfUrl),
      disableAutoFetch: localFile,
      disableRange: !localFile,
      disableStream: localFile,
      isImageDecoderSupported: false,
      isOffscreenCanvasSupported: false,
      useWasm: false,
      useWorkerFetch: false,
      useSystemFonts: true,
      // Some PDFs printed through Firefox/Cairo contain embedded subset fonts
      // whose browser FontFace metrics are wrong. Let pdf.js paint those glyphs
      // as vector paths instead, so their measured layout stays faithful.
      disableFontFace: true,
      // Required for non-Latin scripts (Persian/Arabic/CJK). Without these,
      // CID-font PDFs render glyphs but selection/copy yields garbled text.
      // Files are copied to dist/pdfjs/ by vite-plugin-static-copy.
      cMapUrl: `${import.meta.env.BASE_URL}pdfjs/cmaps/`,
      cMapPacked: true,
      standardFontDataUrl: `${import.meta.env.BASE_URL}pdfjs/standard_fonts/`,
    });
    task.promise
      .then((doc) => {
        if (cancelled) return;
        const scaledProgress = resumeRatioRef.current * doc.numPages;
        const initialPageIndex = doc.numPages > 1
          ? Math.min(doc.numPages - 1, Math.floor(scaledProgress))
          : 0;
        const initialScrollFraction = resumeRatioRef.current >= 0.999
          ? 1
          : scaledProgress - initialPageIndex;
        pendingScrollFractionRef.current = clampRatio(initialScrollFraction);
        setPdfDoc(doc);
        setPageCount(doc.numPages);
        setPageNumber(initialPageIndex + 1);
      })
      .catch(() => {
        if (!cancelled) {
          setDocumentFailed(true);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setDocumentRendering(false);
        }
      });

    return () => {
      cancelled = true;
      void task.destroy().catch(() => undefined);
    };
  }, [pdfUrl, pendingScrollFractionRef, resumeRatioRef]);

  return {
    pdfDoc,
    pageCount,
    pageNumber,
    setPageNumber,
    documentRendering,
    documentFailed,
  };
}

export type PdfDocumentProxy = pdfjsLib.PDFDocumentProxy;
export type RenderTask = pdfjsLib.RenderTask;
export type TextLayer = pdfjsLib.TextLayer;
