import React, { useState, useEffect } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { FiArrowLeft, FiAlertCircle, FiCpu } from "react-icons/fi";
import { documentService } from "@/services/document/documentService";
import { Document } from "@/types/document.types";
import { DocumentViewer } from "@/features/documents/components/user/DocumentViewer";
import { DocumentMeta } from "@/features/documents/components/user/DocumentMeta";
import Button from "@/components/common/Button";

const DocumentDetailPage: React.FC = () => {
  const { documentId } = useParams<{ documentId: string }>();
  const navigate = useNavigate();
  const [document, setDocument] = useState<Document | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!documentId) return;

    const fetchDocument = async () => {
      setIsLoading(true);
      try {
        const data = await documentService.getDocument(documentId);
        if (data) {
          setDocument(data);
        } else {
          setError("Không tìm thấy tài liệu.");
        }
      } catch (err) {
        console.error("Fetch detail error:", err);
        setError("Đã xảy ra lỗi khi tải tài liệu.");
      } finally {
        setIsLoading(false);
      }
    };

    fetchDocument();
  }, [documentId]);

  // --- LOADING STATE ---
  if (isLoading) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[75vh] bg-transparent">
        <div className="w-12 h-12 border-2 rounded-full border-white/10 border-t-indigo-400 animate-spin" />
        <p className="mt-4 text-sm font-medium text-zinc-400 animate-pulse">
          Đang tải dữ liệu...
        </p>
      </div>
    );
  }

  // --- ERROR STATE ---
  if (error || !document) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[75vh] bg-transparent gap-6 p-4">
        <div className="p-6 rounded-full bg-red-500/10 ring-1 ring-red-500/30">
          <FiAlertCircle className="w-12 h-12 text-red-500" />
        </div>
        <div className="text-center">
          <h2 className="mb-2 text-2xl font-bold text-white">
            Đã có lỗi xảy ra
          </h2>
          <p className="text-gray-400">
            {error || "Không tìm thấy dữ liệu tài liệu này."}
          </p>
        </div>
        <Button
          onClick={() => navigate(-1)}
          className="px-6 py-2 text-white border bg-white/5 border-white/10 hover:bg-white/10"
        >
          Quay lại thư viện
        </Button>
      </div>
    );
  }

  return (
    <div className="min-h-full bg-transparent pb-12 animate-fade-in">
      {/* 1. TOP NAVIGATION & BANNER */}
      <div className="relative pt-4 pb-10 mb-6 overflow-hidden bg-[#111117]/80 rounded-3xl border border-white/[0.08]">
        <div className="relative px-6 mx-auto max-w-7xl">
          {/* Back Button */}
          <button
            onClick={() => navigate(-1)}
            className="flex items-center gap-2 mb-5 text-sm font-medium text-zinc-400 transition-colors hover:text-white group w-fit"
          >
            <div className="p-1.5 rounded-full bg-white/[0.06] group-hover:bg-indigo-500/20 transition-colors">
              <FiArrowLeft className="w-4 h-4" />
            </div>
            Quay lại thư viện
          </button>

          {/* Title Section */}
          <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-3 mb-3">
                <span className="inline-flex items-center px-2.5 py-0.5 rounded-md text-xs font-semibold bg-indigo-500/15 text-indigo-300 border border-indigo-500/25 uppercase tracking-wide">
                  {document.type}
                </span>
                {document.processed && (
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md text-xs font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                    <FiCpu className="w-3 h-3" /> AI Ready
                  </span>
                )}
              </div>
              <h1 className="text-2xl font-bold leading-tight text-zinc-100 md:text-3xl line-clamp-2">
                {document.title}
              </h1>
              <p className="max-w-3xl mt-2 text-sm text-zinc-400 line-clamp-2">
                {document.summary || "Xem trực tiếp bản gốc hoặc nội dung cấu trúc mà AI trích xuất bên dưới."}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* 2. MAIN CONTENT */}
      <div className="mx-auto max-w-7xl">
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
          {/* LEFT COLUMN: VIEWER (8/12) */}
          <div className="lg:col-span-8">
            <DocumentViewer document={document} heightClass="h-[78vh]" />
          </div>

          {/* RIGHT COLUMN: META & ACTIONS (4/12) */}
          <div className="space-y-6 lg:col-span-4">
            <DocumentMeta document={document} />
          </div>
        </div>
      </div>
    </div>
  );
};

export default DocumentDetailPage;
