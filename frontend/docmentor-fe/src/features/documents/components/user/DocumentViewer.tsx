import React, { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import * as mammoth from "mammoth/mammoth.browser";
import { Document } from "@/types/document.types";
import { documentService } from "@/services/document/documentService";
import {
  FiFile,
  FiDownload,
  FiAlertCircle,
  FiLoader,
  FiEye,
  FiCpu,
  FiCopy,
  FiCheck,
} from "react-icons/fi";

interface DocumentViewerProps {
  document: Document;
  heightClass?: string;
}

type PreviewTab = "visual" | "extracted";

export const DocumentViewer: React.FC<DocumentViewerProps> = ({
  document,
  heightClass = "h-[76vh]",
}) => {
  const [activeTab, setActiveTab] = useState<PreviewTab>("visual");
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [rawBlob, setRawBlob] = useState<Blob | null>(null);
  const [docxHtml, setDocxHtml] = useState<string | null>(null);
  const [txtContent, setTxtContent] = useState<string | null>(null);

  const [extractedText, setExtractedText] = useState<string | null>(null);
  const [previewMeta, setPreviewMeta] = useState<{
    totalChars: number;
    totalChunks?: number;
    truncated: boolean;
  } | null>(null);

  const [isLoadingVisual, setIsLoadingVisual] = useState(true);
  const [isLoadingExtracted, setIsLoadingExtracted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const fileType = (document.type || "").toLowerCase().replace(/^\./, "");

  // 1. Load visual original file via authenticated Blob stream (works for Supabase & local files)
  useEffect(() => {
    let isMounted = true;
    let createdObjectUrl: string | null = null;

    const loadVisual = async () => {
      setIsLoadingVisual(true);
      setError(null);
      setBlobUrl(null);
      setRawBlob(null);
      setDocxHtml(null);
      setTxtContent(null);
      setExtractedText(null);
      setPreviewMeta(null);

      try {
        const fetchedBlob = await documentService.getDocumentContent(
          String(document.id)
        );
        if (!isMounted) return;
        setRawBlob(fetchedBlob);

        if (fileType === "pdf") {
          const pdfBlob = new Blob([fetchedBlob], { type: "application/pdf" });
          createdObjectUrl = URL.createObjectURL(pdfBlob);
          setBlobUrl(createdObjectUrl);
        } else if (fileType === "docx") {
          const arrayBuffer = await fetchedBlob.arrayBuffer();
          if (!isMounted) return;
          const result = await mammoth.convertToHtml({ arrayBuffer });
          setDocxHtml(result.value || "<p><em>Tài liệu trống.</em></p>");
        } else if (fileType === "txt" || fileType === "md") {
          const text = await fetchedBlob.text();
          if (!isMounted) return;
          setTxtContent(text);
        } else if (["png", "jpg", "jpeg", "gif", "webp"].includes(fileType)) {
          createdObjectUrl = URL.createObjectURL(fetchedBlob);
          setBlobUrl(createdObjectUrl);
        } else {
          // Unsupported visual format (e.g. legacy .doc) -> switch to AI text tab automatically
          setActiveTab("extracted");
        }
      } catch (err: any) {
        console.error("Viewer visual load error:", err);
        if (isMounted) {
          setError(
            err?.detail ||
              "Không thể tải tệp gốc để hiển thị trực quan. Bạn có thể chuyển sang tab 'Nội dung AI đọc'."
          );
        }
      } finally {
        if (isMounted) setIsLoadingVisual(false);
      }
    };

    loadVisual();
    return () => {
      isMounted = false;
      if (createdObjectUrl) URL.revokeObjectURL(createdObjectUrl);
    };
  }, [document.id, fileType]);

  // 2. Lazy-load extracted Markdown text when user opens "extracted" tab
  useEffect(() => {
    if (activeTab !== "extracted" || extractedText !== null) return;
    let isMounted = true;

    const loadExtracted = async () => {
      setIsLoadingExtracted(true);
      try {
        const res = await documentService.getDocumentPreview(
          String(document.id),
          15000
        );
        if (!isMounted) return;
        setExtractedText(res.preview_text || "");
        setPreviewMeta({
          totalChars: res.total_characters,
          totalChunks: res.total_chunks,
          truncated: res.truncated,
        });
      } catch (err: any) {
        if (isMounted) {
          setExtractedText("Không thể trích xuất nội dung văn bản cho tài liệu này.");
        }
      } finally {
        if (isMounted) setIsLoadingExtracted(false);
      }
    };

    loadExtracted();
    return () => {
      isMounted = false;
    };
  }, [activeTab, document.id, extractedText]);

  const handleDownloadFile = () => {
    if (!rawBlob) return;
    const url = URL.createObjectURL(rawBlob);
    const a = window.document.createElement("a");
    a.href = url;
    const hasExt = document.title.toLowerCase().endsWith(`.${fileType}`);
    a.download = hasExt ? document.title : `${document.title}.${fileType || "bin"}`;
    window.document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const handleCopyText = () => {
    const textToCopy = extractedText || txtContent || "";
    if (!textToCopy) return;
    navigator.clipboard.writeText(textToCopy);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className={`w-full ${heightClass} flex flex-col bg-[#0d0d12] rounded-2xl overflow-hidden border border-white/[0.08]`}>
      {/* Top Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 bg-[#121219] border-b border-white/[0.07] flex-shrink-0">
        <div className="flex items-center gap-1 p-1 bg-[#09090b] border border-white/[0.07] rounded-xl">
          <button
            type="button"
            onClick={() => setActiveTab("visual")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "visual"
                ? "bg-zinc-800 text-zinc-100 shadow-sm"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <FiEye className="w-3.5 h-3.5 text-indigo-400" />
            Xem bản gốc
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("extracted")}
            className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition-all ${
              activeTab === "extracted"
                ? "bg-zinc-800 text-zinc-100 shadow-sm"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <FiCpu className="w-3.5 h-3.5 text-sky-400" />
            Nội dung AI đọc
          </button>
        </div>

        <div className="flex items-center gap-2">
          {(activeTab === "extracted" || fileType === "txt") && (
            <button
              type="button"
              onClick={handleCopyText}
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-zinc-300 bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] rounded-lg transition-all"
            >
              {copied ? (
                <>
                  <FiCheck className="w-3.5 h-3.5 text-emerald-400" /> Đã chép
                </>
              ) : (
                <>
                  <FiCopy className="w-3.5 h-3.5" /> Sao chép
                </>
              )}
            </button>
          )}
          <button
            type="button"
            onClick={handleDownloadFile}
            disabled={!rawBlob}
            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-indigo-300 bg-indigo-500/10 hover:bg-indigo-500 hover:text-white border border-indigo-500/25 rounded-lg transition-all disabled:opacity-40"
          >
            <FiDownload className="w-3.5 h-3.5" /> Tải xuống
          </button>
        </div>
      </div>

      {/* Main Preview Body */}
      <div className="flex-1 min-h-0 relative overflow-hidden">
        {activeTab === "visual" ? (
          isLoadingVisual ? (
            <div className="w-full h-full flex flex-col items-center justify-center gap-3 text-zinc-400">
              <FiLoader className="w-7 h-7 text-indigo-400 animate-spin" />
              <p className="text-sm font-medium">Đang tải bản xem trước...</p>
            </div>
          ) : error ? (
            <div className="w-full h-full flex flex-col items-center justify-center p-6 text-center">
              <FiAlertCircle className="w-10 h-10 mb-3 text-amber-400" />
              <p className="mb-4 text-sm text-zinc-300 max-w-md">{error}</p>
              <button
                type="button"
                onClick={() => setActiveTab("extracted")}
                className="px-4 py-2 text-xs font-semibold text-white bg-indigo-500 hover:bg-indigo-400 rounded-xl transition-all"
              >
                Xem nội dung văn bản trích xuất
              </button>
            </div>
          ) : fileType === "pdf" && blobUrl ? (
            <iframe
              src={blobUrl}
              className="w-full h-full border-0 bg-[#18181f]"
              title={document.title}
            />
          ) : fileType === "docx" && docxHtml !== null ? (
            <div className="w-full h-full overflow-y-auto custom-scrollbar p-6 md:p-10 bg-[#0f0f15]">
              <div
                className="max-w-3xl mx-auto prose prose-invert prose-zinc prose-headings:text-zinc-100 prose-p:text-zinc-300 prose-p:leading-relaxed prose-table:border-collapse prose-th:border prose-th:border-white/15 prose-th:bg-white/5 prose-th:p-2.5 prose-td:border prose-td:border-white/10 prose-td:p-2.5"
                dangerouslySetInnerHTML={{ __html: docxHtml }}
              />
            </div>
          ) : (fileType === "txt" || fileType === "md") && txtContent !== null ? (
            <div className="w-full h-full overflow-y-auto custom-scrollbar p-6 bg-[#0f0f15]">
              <pre className="max-w-3xl mx-auto font-mono text-sm leading-relaxed text-zinc-200 whitespace-pre-wrap break-words">
                {txtContent}
              </pre>
            </div>
          ) : ["png", "jpg", "jpeg", "gif", "webp"].includes(fileType) && blobUrl ? (
            <div className="w-full h-full flex items-center justify-center p-6 overflow-auto bg-[#0b0b0f]">
              <img
                src={blobUrl}
                alt={document.title}
                className="max-w-full max-h-full object-contain rounded-xl shadow-2xl"
              />
            </div>
          ) : (
            <div className="w-full h-full flex flex-col items-center justify-center p-8 text-center">
              <FiFile className="w-12 h-12 mb-3 text-zinc-500" />
              <p className="mb-4 text-sm text-zinc-400">
                Định dạng <strong className="uppercase">{fileType}</strong> chưa hỗ trợ hiển thị trực quan.
              </p>
              <button
                type="button"
                onClick={() => setActiveTab("extracted")}
                className="px-4 py-2 text-xs font-semibold text-white bg-indigo-500 hover:bg-indigo-400 rounded-xl transition-all"
              >
                Chuyển sang xem văn bản trích xuất
              </button>
            </div>
          )
        ) : (
          /* Tab 2: AI Extracted Markdown Content */
          <div className="w-full h-full overflow-y-auto custom-scrollbar p-6 md:p-8 bg-[#0f0f15]">
            {isLoadingExtracted ? (
              <div className="w-full h-full flex flex-col items-center justify-center gap-3 text-zinc-400">
                <FiLoader className="w-7 h-7 text-sky-400 animate-spin" />
                <p className="text-sm font-medium">Đang trích xuất nội dung cấu trúc...</p>
              </div>
            ) : (
              <div className="max-w-3xl mx-auto">
                {previewMeta && (
                  <div className="flex flex-wrap items-center gap-3 mb-6 pb-4 border-b border-white/[0.07] text-xs text-zinc-400">
                    <span className="px-2.5 py-1 rounded-lg bg-white/[0.04] border border-white/[0.07]">
                      Tổng ký tự:{" "}
                      <strong className="text-zinc-200">
                        {previewMeta.totalChars.toLocaleString("vi-VN")}
                      </strong>
                    </span>
                    {previewMeta.totalChunks !== undefined && previewMeta.totalChunks !== null && (
                      <span className="px-2.5 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/20 text-indigo-300">
                        {previewMeta.totalChunks} Vector Chunks
                      </span>
                    )}
                    {previewMeta.truncated && (
                      <span className="text-zinc-500 italic">
                        (Đang hiển thị 15.000 ký tự đầu tiên)
                      </span>
                    )}
                  </div>
                )}
                <div className="prose prose-invert prose-sm md:prose-base max-w-none prose-headings:text-zinc-100 prose-p:text-zinc-300 prose-table:border prose-table:border-white/10 prose-th:bg-white/5 prose-th:p-2.5 prose-td:p-2.5 prose-td:border-t prose-td:border-white/10">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {extractedText || "_Không có nội dung văn bản._"}
                  </ReactMarkdown>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
