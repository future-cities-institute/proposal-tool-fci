"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, ChevronDown, ChevronUp, Download, FileSpreadsheet, FileText, Loader2, RefreshCcw, Save, Sparkles, Undo2 } from "lucide-react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import type { ProposalAnalysis, ProposalAnalysisSection } from "@/lib/api";
import { exportDraftDocx, exportDraftPdf, getProposalAnalysis, reanalyzeProposal, rewriteProposalSection } from "@/lib/api";

function MetricScorePill({ score }: { score: number }) {
  const clamped = Math.max(0, Math.min(100, score));
  const circumference = 2 * Math.PI * 10;
  const dash = circumference - (circumference * clamped) / 100;

  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground">
      <svg viewBox="0 0 24 24" className="h-4 w-4">
        <circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" strokeOpacity="0.2" strokeWidth="3" />
        <circle
          cx="12"
          cy="12"
          r="10"
          fill="none"
          stroke="hsl(var(--primary))"
          strokeWidth="3"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={dash}
          transform="rotate(-90 12 12)"
        />
      </svg>
      {clamped}%
    </span>
  );
}

function sanitizeSnippet(snippet?: string | null) {
  if (!snippet) return null;
  return snippet.replace(/\s+/g, " ").trim().slice(0, 160);
}

function scoreBand(score: number) {
  if (score >= 85) {
    return {
      ring: "border-emerald-400/40 bg-emerald-500/10",
      accent: "text-emerald-300",
      bar: "bg-emerald-400",
      label: "Strong",
    };
  }
  if (score >= 70) {
    return {
      ring: "border-cyan-400/40 bg-cyan-500/10",
      accent: "text-cyan-300",
      bar: "bg-cyan-400",
      label: "Promising",
    };
  }
  if (score >= 55) {
    return {
      ring: "border-amber-400/40 bg-amber-500/10",
      accent: "text-amber-300",
      bar: "bg-amber-400",
      label: "Needs work",
    };
  }
  return {
    ring: "border-rose-400/40 bg-rose-500/10",
    accent: "text-rose-300",
    bar: "bg-rose-400",
    label: "At risk",
  };
}

function findSentenceBounds(text: string, matchStart: number, matchEnd: number) {
  const boundaryPattern = /[.!?]\s|\n/;
  let sentenceStart = 0;
  for (let index = matchStart - 1; index >= 0; index -= 1) {
    const slice = text.slice(index, index + 2);
    if (boundaryPattern.test(slice)) {
      sentenceStart = index + slice.length;
      break;
    }
  }

  let sentenceEnd = text.length;
  for (let index = matchEnd; index < text.length; index += 1) {
    const slice = text.slice(index, index + 2);
    if (boundaryPattern.test(slice)) {
      sentenceEnd = index + 1;
      break;
    }
  }

  return {
    start: Math.max(0, sentenceStart),
    end: Math.min(text.length, sentenceEnd),
  };
}

function highlightText(text: string, snippets: string[]) {
  let nodes: ReactNode[] = [text];
  let matched = false;

  for (const snippet of snippets) {
    if (!snippet || snippet.length < 18) continue;
    nodes = nodes.flatMap((node, index) => {
      if (typeof node !== "string") return [node];
      const foundAt = node.toLowerCase().indexOf(snippet.toLowerCase());
      if (foundAt === -1) return [node];
      matched = true;
      const rawEnd = foundAt + snippet.length;
      const sentenceBounds = findSentenceBounds(node, foundAt, rawEnd);
      const shouldExpandToSentence =
        snippet.length >= 32 && sentenceBounds.end - sentenceBounds.start <= 320;
      const highlightStart = shouldExpandToSentence ? sentenceBounds.start : foundAt;
      const highlightEnd = shouldExpandToSentence ? sentenceBounds.end : rawEnd;
      const before = node.slice(0, highlightStart);
      const match = node.slice(highlightStart, highlightEnd).trim();
      const after = node.slice(highlightEnd);
      return [
        before,
        <mark
          key={`mark-${index}-${highlightStart}`}
          className="rounded bg-rose-200/80 px-1 py-0.5 text-slate-900 shadow-[0_0_0_1px_rgba(244,63,94,0.12)]"
        >
          {match}
        </mark>,
        after,
      ];
    });
  }

  return { nodes, matched };
}

function paragraphMatchesAnchor(paragraph: string, anchor: string) {
  const normalizedParagraph = paragraph.replace(/\s+/g, " ").toLowerCase();
  const normalizedAnchor = anchor.replace(/\s+/g, " ").toLowerCase();
  return normalizedParagraph.includes(normalizedAnchor) || normalizedAnchor.includes(normalizedParagraph.slice(0, 120));
}

function compactIssueText(text?: string | null, maxLength = 180) {
  const normalized = (text || "").replace(/\s+/g, " ").trim();
  if (!normalized) return "";
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength).trimEnd()}...`;
}

function formatExportTimestamp(value: string | Date) {
  const dateValue = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(dateValue.getTime())) {
    return typeof value === "string" ? value : "";
  }
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(dateValue);
}

function linkedEvidenceFallback(sectionTitle?: string | null) {
  if (sectionTitle) {
    return `Section-wide issue for ${sectionTitle}.`;
  }
  return "Report-wide issue.";
}

function splitSectionParagraphs(text: string) {
  return (text || "")
    .split(/\n{2,}/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean);
}

function formatSectionBodyForPreview(text: string) {
  const normalized = (text || "").replace(/\r\n/g, "\n").trim();
  return normalized
    .replace(/([^\n])(?:[ \t]+)(Q\d+[a-z]?:)/gi, "$1\n\n$2")
    .replace(/([^\n])(?:[ \t]+)(\d+\.\s+Section\s+\d+:)/gi, "$1\n\n$2")
    .replace(/([^\n])(?:[ \t]+)(\d+(?:[a-z])?:\s)/gi, "$1\n\n$2")
    .replace(/\n{3,}/g, "\n\n");
}

function looksQuestionLikeParagraph(paragraph: string) {
  const normalized = paragraph.replace(/\s+/g, " ").trim();
  if (/^q\d+[a-z]?:/i.test(normalized)) return true;
  if (/^\d+[.)]\s/.test(normalized) && normalized.includes("?")) return true;
  if (/^section\s+\d+/i.test(normalized)) return true;
  if (normalized.endsWith("?")) return true;
  return false;
}

function looksResponseLikeParagraph(paragraph: string) {
  const normalized = paragraph.replace(/\s+/g, " ").trim();
  if (!normalized) return false;
  if (looksQuestionLikeParagraph(normalized)) return false;
  if (/^\[no answer generated\]$/i.test(normalized)) return false;
  if (/^document overview$/i.test(normalized)) return false;
  if (normalized.length < 60) return false;
  return /\b(we|our|the project|the proposal|this initiative|this project)\b/i.test(normalized);
}

function normalizedComparisonText(value?: string | null) {
  return (value || "").replace(/\s+/g, " ").trim().toLowerCase();
}

function tokenizeEvidenceText(value?: string | null) {
  return normalizedComparisonText(value)
    .split(/[^a-z0-9$]+/i)
    .filter((token) => token.length >= 4);
}

function scoreParagraphMatch(paragraph: string, references: string[]) {
  const normalizedParagraph = normalizedComparisonText(paragraph);
  if (!normalizedParagraph) return -Infinity;

  let score = 0;
  for (const reference of references) {
    const normalizedReference = normalizedComparisonText(reference);
    if (!normalizedReference) continue;
    if (normalizedParagraph.includes(normalizedReference)) {
      score += 200;
      continue;
    }

    const referenceTokens = tokenizeEvidenceText(reference);
    if (!referenceTokens.length) continue;
    const matchedTokens = referenceTokens.filter((token) => normalizedParagraph.includes(token));
    if (matchedTokens.length) {
      score += matchedTokens.length * 8;
      score += matchedTokens.length / referenceTokens.length >= 0.6 ? 20 : 0;
    }
  }

  if (looksQuestionLikeParagraph(paragraph)) score -= 75;
  if (looksResponseLikeParagraph(paragraph)) score += 28;
  else score -= 8;

  return score;
}

function resolveIssueEvidenceParagraph(
  sectionBody: string,
  issue: {
    anchor_text?: string | null;
    excerpt?: string | null;
    message?: string | null;
    recommendation?: string | null;
  }
) {
  const paragraphs = splitSectionParagraphs(sectionBody);
  if (!paragraphs.length) return null;

  const references = [issue.anchor_text, issue.excerpt, issue.message, issue.recommendation]
    .map((value) => (value || "").trim())
    .filter(Boolean);
  if (!references.length) return null;

  const scoredParagraphs = paragraphs
    .map((paragraph) => ({
      paragraph,
      score: scoreParagraphMatch(paragraph, references),
    }))
    .sort((left, right) => right.score - left.score);

  const best = scoredParagraphs[0];
  if (!best || best.score < 40) return null;
  if (looksQuestionLikeParagraph(best.paragraph)) return null;
  if (!looksResponseLikeParagraph(best.paragraph)) return null;
  if (best.paragraph.replace(/\s+/g, " ").trim().length > 420) return null;
  return best.paragraph;
}

function replaceParagraphInBody(sectionBody: string, targetParagraph: string, nextParagraph: string) {
  if (!targetParagraph.trim()) return nextParagraph;
  const normalizedBody = sectionBody.replace(/\r\n/g, "\n");
  const updated = normalizedBody.replace(targetParagraph, nextParagraph.trim());
  return updated === normalizedBody ? nextParagraph.trim() : updated;
}

function buildTargetedRewritePrompt({
  metricLabel,
  sectionTitle,
  issueMessage,
  evidenceParagraph,
  anchorText,
  excerpt,
  fallbackRecommendation,
}: {
  metricLabel?: string | null;
  sectionTitle?: string | null;
  issueMessage?: string | null;
  evidenceParagraph?: string | null;
  anchorText?: string | null;
  excerpt?: string | null;
  fallbackRecommendation?: string | null;
}) {
  const questionLabel =
    extractQuestionLabel(evidenceParagraph) ||
    extractQuestionLabel(anchorText) ||
    extractQuestionLabel(excerpt) ||
    extractQuestionLabel(issueMessage);
  if (evidenceParagraph) {
    if (questionLabel) {
      return `Revise only the answer to ${questionLabel} in ${sectionTitle || "this section"} to improve ${metricLabel || "this issue"}. Preserve the question text and keep all other answers unchanged. Focus on this weakness: ${compactIssueText(issueMessage, 160)} Passage: ${evidenceParagraph}`;
    }
    return `Revise only the affected passage from ${sectionTitle || "this section"} to improve ${metricLabel || "this issue"}. Keep unrelated answers unchanged. Focus on this weakness: ${compactIssueText(issueMessage, 160)} Passage: ${evidenceParagraph}`;
  }
  return (
    fallbackRecommendation ||
    `Revise only the relevant passage in ${sectionTitle || "this section"} to improve ${metricLabel || "this issue"}, without changing unrelated answers.`
  );
}

function extractQuestionLabel(text?: string | null) {
  const match = (text || "").match(/\b(Q\d+[a-z]?|\d+[a-z]?):/i);
  return match ? match[1].toUpperCase() : null;
}

function buildSectionRewritePrompt({
  sectionTitle,
  issues,
}: {
  sectionTitle?: string | null;
  issues: Array<{ metricLabel: string; message?: string | null }>;
}) {
  const summarizedIssues = issues
    .slice(0, 4)
    .map((issue) => `${issue.metricLabel}: ${compactIssueText(issue.message, 120)}`)
    .join(" | ");
  return `Revise only ${sectionTitle || "this section"} to address the following issues in one coherent pass: ${summarizedIssues}. Keep unrelated sections and answers unchanged.`;
}

function resolveLinkedEvidence({
  anchorText,
  excerpt,
  message,
  recommendation,
  resolvedParagraph,
  sectionTitle,
}: {
  anchorText?: string | null;
  excerpt?: string | null;
  message?: string | null;
  recommendation?: string | null;
  resolvedParagraph?: string | null;
  sectionTitle?: string | null;
}) {
  if (resolvedParagraph) return resolvedParagraph;
  const candidates = [anchorText, excerpt]
    .map((value) => (value || "").replace(/\s+/g, " ").trim())
    .filter(Boolean);
  const messageText = normalizedComparisonText(message);
  const recommendationText = normalizedComparisonText(recommendation);

  const evidence = candidates.find((candidate) => {
    const normalizedCandidate = normalizedComparisonText(candidate);
    if (!normalizedCandidate) return false;
    if (normalizedCandidate === messageText || normalizedCandidate === recommendationText) return false;
    if (messageText && normalizedCandidate.includes(messageText)) return false;
    if (recommendationText && normalizedCandidate.includes(recommendationText)) return false;
    return true;
  });

  return evidence || linkedEvidenceFallback(sectionTitle);
}

function splitContinuousPreview(text: string) {
  const normalized = (text || "").replace(/\r\n/g, "\n");
  const headingPattern =
    /(?=^\s*(?:section|part|appendix)\s+[a-z0-9]+[:.\-]?\s+.+$|^\s*\d+(?:\.\d+)?[:.)-]\s+.+$)/gim;
  const parts = normalized
    .split(headingPattern)
    .map((part) => part.trim())
    .filter(Boolean);

  if (parts.length >= 2) {
    return parts.map((part, index) => {
      const lines = part.split(/\n+/).map((line) => line.trim()).filter(Boolean);
      return {
        title: lines[0] || `Extracted section ${index + 1}`,
        body: lines.slice(1).join("\n\n") || part,
      };
    });
  }

  return normalized
    .split(/\n{2,}/)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part, index) => ({ title: `Extracted block ${index + 1}`, body: part }));
}

type EditorReviewState =
  | "idle"
  | "draft_updated"
  | "resolved"
  | "improved"
  | "unchanged"
  | "worsened";

type EditorReviewSnapshot = {
  metricId: string;
  sectionKey: string;
  issueId?: string | null;
  confidenceScore: number;
  issuesCount: number;
};

type SectionUndoEntry = {
  sectionKey: string;
  previousBody: string;
};

type RewritePreviewState = {
  text: string;
  scope: "paragraph" | "section";
  sourceText?: string | null;
};

export default function ImproveDraftPage({ params }: { params: { proposalId: string } }) {
  const proposalId = params.proposalId;
  const queryClient = useQueryClient();
  const sectionRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const [sections, setSections] = useState<ProposalAnalysisSection[]>([]);
  const [selectedMetricId, setSelectedMetricId] = useState<string | null>(null);
  const [selectedIssueId, setSelectedIssueId] = useState<string | null>(null);
  const [selectedSectionKey, setSelectedSectionKey] = useState<string | null>(null);
  const [editorPrompt, setEditorPrompt] = useState("");
  const [rewritePreview, setRewritePreview] = useState<RewritePreviewState | null>(null);
  const [editorReviewState, setEditorReviewState] = useState<EditorReviewState>("idle");
  const [editorReviewSnapshot, setEditorReviewSnapshot] = useState<EditorReviewSnapshot | null>(null);
  const [sectionUndoStack, setSectionUndoStack] = useState<SectionUndoEntry[]>([]);

  const analysisQuery = useQuery({
    queryKey: ["proposal-analysis", proposalId],
    queryFn: () => getProposalAnalysis(proposalId),
  });

  const analysis = analysisQuery.data;

  useEffect(() => {
    if (!analysis) return;
    setSections(
      analysis.sections.map((section) => ({
        ...section,
        body: formatSectionBodyForPreview(section.body),
      }))
    );
    const firstFlaggedMetric =
      analysis.categories.flatMap((category) => category.metrics).find((metric) => metric.issues_count > 0) ||
      analysis.categories[0]?.metrics[0];
    setSelectedMetricId((current) => current || firstFlaggedMetric?.id || null);
    const firstActionableIssue =
      firstFlaggedMetric?.issues.find((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph") ||
      null;
    setSelectedIssueId((current) => current || firstActionableIssue?.issue_id || null);
    setSelectedSectionKey(
      (current) => current || firstActionableIssue?.section_key || analysis.sections[0]?.key || null
    );
  }, [analysis]);

  const allMetrics = useMemo(
    () => analysis?.categories.flatMap((category) => category.metrics) || [],
    [analysis]
  );

  const sortedMetrics = useMemo(
    () =>
      [...allMetrics].sort((left, right) => {
        if (right.issues_count !== left.issues_count) return right.issues_count - left.issues_count;
        if (left.score !== right.score) return left.score - right.score;
        return left.label.localeCompare(right.label);
      }),
    [allMetrics]
  );

  const actionableMetrics = useMemo(
    () =>
      sortedMetrics.filter((metric) =>
        metric.issues.some((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph")
      ),
    [sortedMetrics]
  );

  const generalMetrics = useMemo(
    () =>
      sortedMetrics.filter(
        (metric) =>
          metric.issues_count > 0 &&
          !metric.issues.some((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph")
      ),
    [sortedMetrics]
  );

  const selectedMetric = useMemo(
    () => allMetrics.find((metric) => metric.id === selectedMetricId) || null,
    [allMetrics, selectedMetricId]
  );

  const actionableIssueCards = useMemo(
    () => {
      const sectionOrder = new Map(sections.map((section, index) => [section.key, section.order ?? index]));
      return actionableMetrics
        .flatMap((metric) =>
          metric.issues
            .filter((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph")
            .map((issue) => ({
              metricId: metric.id,
              metricLabel: metric.label,
              metricDescription: metric.description,
              metricScore: metric.score,
              issue,
              sectionTitle:
                sections.find((section) => section.key === issue.section_key)?.title || "Linked section",
            }))
        )
        .sort((left, right) => {
          const leftOrder = sectionOrder.get(left.issue.section_key) ?? Number.MAX_SAFE_INTEGER;
          const rightOrder = sectionOrder.get(right.issue.section_key) ?? Number.MAX_SAFE_INTEGER;
          if (leftOrder !== rightOrder) {
            return leftOrder - rightOrder;
          }
          if (left.metricLabel !== right.metricLabel) {
            return left.metricLabel.localeCompare(right.metricLabel);
          }
          return (left.issue.issue_id || "").localeCompare(right.issue.issue_id || "");
        });
    },
    [actionableMetrics, sections]
  );

  const actionableIssueGroups = useMemo(() => {
    const grouped = new Map<
      string,
      {
        sectionKey: string;
        sectionTitle: string;
        issues: typeof actionableIssueCards;
      }
    >();

    actionableIssueCards.forEach((item) => {
      const key = item.issue.section_key;
      const existing = grouped.get(key);
      if (existing) {
        existing.issues.push(item);
        return;
      }
      grouped.set(key, {
        sectionKey: key,
        sectionTitle: item.sectionTitle,
        issues: [item],
      });
    });

    return Array.from(grouped.values());
  }, [actionableIssueCards]);

  const generalSignalSummary = useMemo(
    () =>
      generalMetrics.slice(0, 3).map((metric) => ({
        id: metric.id,
        label: metric.label,
        score: metric.score,
        issuesCount: metric.issues_count,
        summary: metric.summary,
      })),
    [generalMetrics]
  );

  const selectedMetricActionableIssues = useMemo(
    () =>
      selectedMetric?.issues.filter((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph") ||
      [],
    [selectedMetric]
  );

  const selectedSection = useMemo(
    () => sections.find((section) => section.key === selectedSectionKey) || null,
    [sections, selectedSectionKey]
  );

  const selectedSectionIssueGroup = useMemo(
    () => actionableIssueGroups.find((group) => group.sectionKey === selectedSectionKey) || null,
    [actionableIssueGroups, selectedSectionKey]
  );

  const workingAnalysis: ProposalAnalysis | null = useMemo(
    () => (analysis ? { ...analysis, sections } : null),
    [analysis, sections]
  );

  const continuousPreviewBlocks = useMemo(
    () => splitContinuousPreview(workingAnalysis?.raw_preview_text || ""),
    [workingAnalysis?.raw_preview_text]
  );

  const categoryCards = useMemo(
    () =>
      (workingAnalysis?.categories || []).map((category) => {
        const weakestMetrics = [...category.metrics]
          .sort((left, right) => left.score - right.score || right.issues_count - left.issues_count)
          .slice(0, 2)
          .map((metric) => metric.label);
        return {
          ...category,
          weakestMetrics,
        };
      }),
    [workingAnalysis?.categories]
  );

  const reanalyzeMutation = useMutation({
    mutationFn: (nextSections: ProposalAnalysisSection[]) =>
      reanalyzeProposal({ proposal_id: proposalId, sections: nextSections }),
    onSuccess: (result) => {
      queryClient.setQueryData(["proposal-analysis", proposalId], result);
      setSections(result.sections);
      if (editorReviewSnapshot) {
        const updatedMetric = result.categories
          .flatMap((category) => category.metrics)
          .find((metric) => metric.id === editorReviewSnapshot.metricId);
        const updatedIssue =
          updatedMetric?.issues.find(
            (issue) =>
              issue.section_key === editorReviewSnapshot.sectionKey &&
              (!editorReviewSnapshot.issueId || issue.issue_id === editorReviewSnapshot.issueId)
          ) ||
          updatedMetric?.issues.find((issue) => issue.section_key === editorReviewSnapshot.sectionKey) ||
          null;
        if (!updatedIssue) {
          setEditorReviewState("resolved");
        } else {
          const confidenceDelta = updatedIssue.confidence_score - editorReviewSnapshot.confidenceScore;
          const issueCountDelta = (updatedMetric?.issues_count || 0) - editorReviewSnapshot.issuesCount;
          if (confidenceDelta <= -8 || issueCountDelta < 0) {
            setEditorReviewState("improved");
          } else if (confidenceDelta >= 8 || issueCountDelta > 0) {
            setEditorReviewState("worsened");
          } else {
            setEditorReviewState("unchanged");
          }
        }
      } else {
        setEditorReviewState("idle");
      }
    },
  });

  const rewriteMutation = useMutation({
    mutationFn: async () => {
      if (!selectedSection) throw new Error("Select a section first.");
      const rewriteScope: "paragraph" | "section" = selectedIssueEvidenceParagraph ? "paragraph" : "section";
      const fallbackInstruction =
        rewriteScope === "paragraph"
          ? buildTargetedRewritePrompt({
              metricLabel: selectedMetric?.label,
              sectionTitle: selectedSection.title,
              issueMessage: selectedActionableIssue?.message,
              evidenceParagraph: selectedIssueEvidenceParagraph,
              anchorText: selectedActionableIssue?.anchor_text,
              excerpt: selectedActionableIssue?.excerpt,
              fallbackRecommendation: selectedActionableIssue?.recommendation,
            })
          : buildSectionRewritePrompt({
              sectionTitle: selectedSection.title,
              issues:
                selectedSectionIssueGroup?.issues.map((item) => ({
                  metricLabel: item.metricLabel,
                  message: item.issue.message,
                })) || [],
            });
      return rewriteProposalSection({
        proposal_id: proposalId,
        section_key: selectedSection.key,
        rewrite_scope: rewriteScope,
        target_text: rewriteScope === "paragraph" ? selectedIssueEvidenceParagraph || undefined : undefined,
        metric_id: selectedMetric?.id,
        issue_id: selectedActionableIssue?.issue_id,
        issue_message: selectedActionableIssue?.message,
        issue_recommendation: selectedActionableIssue?.recommendation,
        instruction: editorPrompt.trim() || fallbackInstruction,
      });
    },
    onSuccess: (result) => {
      setRewritePreview({
        text: result.rewritten_text,
        scope: result.rewrite_scope,
        sourceText: result.source_text,
      });
    },
  });

  const selectedActionableIssue = useMemo(
    () => {
      if (!selectedMetricActionableIssues.length) return null;
      return (
        selectedMetricActionableIssues.find((issue) => issue.issue_id === selectedIssueId) ||
        selectedMetricActionableIssues[0]
      );
    },
    [selectedIssueId, selectedMetricActionableIssues]
  );
  const selectedMetricIsActionable = Boolean(selectedActionableIssue);

  const selectedIssueEvidenceParagraph = useMemo(
    () =>
      selectedSection && selectedSection.title !== "Document Overview" && selectedActionableIssue
        ? resolveIssueEvidenceParagraph(selectedSection.body, selectedActionableIssue)
        : null,
    [selectedSection, selectedActionableIssue]
  );

  useEffect(() => {
    setRewritePreview(null);
    setEditorPrompt(
      selectedIssueEvidenceParagraph
        ? buildTargetedRewritePrompt({
            metricLabel: selectedMetric?.label,
            sectionTitle: selectedSection?.title,
            issueMessage: selectedActionableIssue?.message,
            evidenceParagraph: selectedIssueEvidenceParagraph,
            anchorText: selectedActionableIssue?.anchor_text,
            excerpt: selectedActionableIssue?.excerpt,
            fallbackRecommendation: selectedActionableIssue?.recommendation,
          })
        : buildSectionRewritePrompt({
            sectionTitle: selectedSection?.title,
            issues:
              selectedSectionIssueGroup?.issues.map((item) => ({
                metricLabel: item.metricLabel,
                message: item.issue.message,
              })) || [],
          })
    );
    setEditorReviewState("idle");
    setEditorReviewSnapshot(null);
  }, [
    selectedActionableIssue?.message,
    selectedActionableIssue?.recommendation,
    selectedSection?.key,
    selectedSection?.title,
    selectedMetric?.label,
    selectedIssueId,
    selectedIssueEvidenceParagraph,
    selectedSectionIssueGroup,
  ]);

  const focusIssueContext = (metricId: string, issueId?: string | null) => {
    const isSameIssue = selectedMetricId === metricId && selectedIssueId === (issueId || null);
    if (isSameIssue) {
      setSelectedMetricId(null);
      setSelectedIssueId(null);
      setSelectedSectionKey(null);
      return;
    }
    const metric = allMetrics.find((item) => item.id === metricId);
    const actionableIssues =
      metric?.issues.filter((issue) => issue.anchor_type === "text" || issue.anchor_type === "paragraph") || [];
    const targetIssue =
      actionableIssues.find((issue) => issue.issue_id === issueId) ||
      actionableIssues[0] ||
      null;
    setSelectedMetricId(metricId);
    setSelectedIssueId(targetIssue?.issue_id || null);
    const linkedSection = targetIssue?.section_key || null;
    if (linkedSection) {
      setSections((current) =>
        current.map((section) =>
          section.key === linkedSection ? { ...section, body: formatSectionBodyForPreview(section.body) } : section
        )
      );
      setSelectedSectionKey(linkedSection);
      window.setTimeout(() => {
        sectionRefs.current[linkedSection]?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 80);
    } else {
      setSelectedSectionKey(null);
    }
  };

  const downloadReport = () => {
    if (!workingAnalysis) return;
    const blob = new Blob([JSON.stringify(workingAnalysis, null, 2)], { type: "application/json" });
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${workingAnalysis.analysis.file_name.replace(/\.[^.]+$/, "")}_analysis.json`;
    link.click();
    window.URL.revokeObjectURL(url);
  };

  const updateSectionBody = (sectionKey: string, nextBody: string, options?: { recordUndo?: boolean }) => {
    const formattedBody = formatSectionBodyForPreview(nextBody);
    setSections((current) => {
      const currentSection = current.find((section) => section.key === sectionKey);
      if (!currentSection || currentSection.body === formattedBody) return current;
      if (options?.recordUndo !== false) {
        setSectionUndoStack((stack) => [...stack, { sectionKey, previousBody: currentSection.body }].slice(-50));
      }
      return current.map((section) =>
        section.key === sectionKey ? { ...section, body: formattedBody } : section
      );
    });
    setEditorReviewState("draft_updated");
  };

  const undoLastChange = () => {
    const lastEntry = sectionUndoStack[sectionUndoStack.length - 1];
    if (!lastEntry) return;
    setSectionUndoStack((stack) => stack.slice(0, -1));
    updateSectionBody(lastEntry.sectionKey, lastEntry.previousBody, { recordUndo: false });
  };

  const rerunAnalysis = (nextSections: ProposalAnalysisSection[] = sections) => {
    if (selectedMetric && selectedSectionKey) {
      setEditorReviewSnapshot({
        metricId: selectedMetric.id,
        sectionKey: selectedSectionKey,
        issueId: selectedActionableIssue?.issue_id || null,
        confidenceScore: selectedActionableIssue?.confidence_score || 0,
        issuesCount: selectedMetric.issues_count,
      });
    } else {
      setEditorReviewSnapshot(null);
    }
    reanalyzeMutation.mutate(nextSections);
  };

  const exportImprovedDraft = async (format: "pdf" | "docx") => {
    if (!workingAnalysis) return;
    const exportedAt = formatExportTimestamp(new Date());
    const payload = {
      grant_name: workingAnalysis.analysis.file_name,
      project_title: workingAnalysis.analysis.file_name.replace(/\.[^.]+$/, ""),
      applicant_organization: "",
      region: "",
      project_summary: "",
      overall_score: workingAnalysis.overall_score,
      issue_count: workingAnalysis.issue_count,
      exported_at: exportedAt,
      analysis_timestamp: formatExportTimestamp(workingAnalysis.analysis.last_analyzed_at),
      progress_categories: workingAnalysis.categories.map((category) => ({
        label: category.label,
        score: category.score,
        issues: category.issues,
        weakest_metrics: category.metrics
          .slice()
          .sort((left, right) => left.score - right.score)
          .slice(0, 2)
          .map((metric) => metric.label),
      })),
      sections: sections.map((section) => ({ key: section.key, title: section.title, body: section.body })),
    };
    const blob = format === "pdf" ? await exportDraftPdf(payload) : await exportDraftDocx(payload);
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${workingAnalysis.analysis.file_name.replace(/\.[^.]+$/, "")}_improved.${format}`;
    link.click();
    window.URL.revokeObjectURL(url);
  };

  const applyRewritePreview = () => {
    if (!rewritePreview || !selectedSectionKey) return;
    if (rewritePreview.scope === "paragraph" && selectedSection && (rewritePreview.sourceText || selectedIssueEvidenceParagraph)) {
      updateSectionBody(
        selectedSectionKey,
        replaceParagraphInBody(
          selectedSection.body,
          rewritePreview.sourceText || selectedIssueEvidenceParagraph || "",
          rewritePreview.text
        )
      );
    } else {
      updateSectionBody(selectedSectionKey, rewritePreview.text);
    }
    setRewritePreview(null);
  };

  if (analysisQuery.isLoading) {
    return (
      <div className="min-h-screen">
        <header className="border-b border-border bg-card/80 backdrop-blur-sm">
          <div className="container mx-auto flex h-14 items-center justify-between px-4">
            <Link href="/" className="flex items-center gap-2 text-muted-foreground hover:text-foreground">
              <ArrowLeft className="h-4 w-4" />
              Home
            </Link>
            <ThemeToggle />
          </div>
        </header>
        <main className="container mx-auto max-w-5xl px-4 py-12">
          <Card className="border-primary/20 bg-card/80">
            <CardContent className="flex min-h-[320px] items-center justify-center">
              <div className="flex items-center gap-3 text-muted-foreground">
                <Loader2 className="h-5 w-5 animate-spin text-primary" />
                Parsing and analyzing your uploaded draft...
              </div>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  if (analysisQuery.isError || !analysis || !workingAnalysis) {
    return (
      <div className="min-h-screen">
        <header className="border-b border-border bg-card/80 backdrop-blur-sm">
          <div className="container mx-auto flex h-14 items-center justify-between px-4">
            <Link href="/" className="flex items-center gap-2 text-muted-foreground hover:text-foreground">
              <ArrowLeft className="h-4 w-4" />
              Home
            </Link>
            <ThemeToggle />
          </div>
        </header>
        <main className="container mx-auto max-w-4xl px-4 py-12">
          <Card className="border-destructive/30 bg-destructive/10">
            <CardHeader>
              <CardTitle>Could not load this proposal analysis</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-sm text-muted-foreground">
              <p>{analysisQuery.error instanceof Error ? analysisQuery.error.message : "Unknown error."}</p>
              <div className="flex gap-3">
                <Button onClick={() => analysisQuery.refetch()}>Try again</Button>
                <Link href="/">
                  <Button variant="outline">Back to home</Button>
                </Link>
              </div>
            </CardContent>
          </Card>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-border bg-card/90 backdrop-blur-sm">
        <div className="container mx-auto flex h-14 items-center justify-between px-4">
          <Link href="/" className="flex items-center gap-2 text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" />
            Home
          </Link>
          <div className="text-sm text-muted-foreground">Improve Existing Draft</div>
          <ThemeToggle />
        </div>
      </header>
      <main className="container mx-auto max-w-[1600px] px-4 py-8">
        <div className="space-y-6">
          <Card className="border-primary/20 bg-card/80 backdrop-blur-sm">
            <CardHeader className="gap-4">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-2">
                  <CardTitle className="text-2xl">Improve Existing Draft</CardTitle>
                  <p className="max-w-3xl text-sm text-muted-foreground">{workingAnalysis.report_summary}</p>
                  <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                    <span className="rounded-full border border-border px-3 py-1">
                      {workingAnalysis.analysis.file_name}
                    </span>
                    <span className="rounded-full border border-border px-3 py-1">
                      Last analyzed {new Date(workingAnalysis.analysis.last_analyzed_at).toLocaleString()}
                    </span>
                    <span className="rounded-full border border-border px-3 py-1">{sections.length} sections</span>
                    <span className="rounded-full border border-border px-3 py-1">
                      {workingAnalysis.issue_count} findings
                    </span>
                    <span className="rounded-full border border-border px-3 py-1">
                      Extraction: {workingAnalysis.extraction.confidence}
                    </span>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="outline"
                    onClick={() => rerunAnalysis()}
                    disabled={reanalyzeMutation.isPending}
                  >
                    {reanalyzeMutation.isPending ? (
                      <>
                        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                        Re-running
                      </>
                    ) : (
                      <>
                        <RefreshCcw className="mr-2 h-4 w-4" />
                        Re-run analysis
                      </>
                    )}
                  </Button>
                  <Button variant="outline" onClick={() => exportImprovedDraft("pdf")}>
                    <FileText className="mr-2 h-4 w-4" />
                    Export PDF
                  </Button>
                  <Button variant="outline" onClick={() => exportImprovedDraft("docx")}>
                    <FileSpreadsheet className="mr-2 h-4 w-4" />
                    Export DOCX
                  </Button>
                  <Button onClick={downloadReport}>
                    <Download className="mr-2 h-4 w-4" />
                    Download report
                  </Button>
                </div>
              </div>
            </CardHeader>
          </Card>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
            {(() => {
              const overallBand = scoreBand(workingAnalysis.overall_score);
              return (
                <Card className={`border ${overallBand.ring} bg-card/80 backdrop-blur-sm xl:col-span-1`}>
                  <CardContent className="space-y-4 p-5">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                          Overall Score
                        </p>
                        <p className={`mt-2 text-4xl font-semibold ${overallBand.accent}`}>
                          {workingAnalysis.overall_score}
                        </p>
                      </div>
                      <MetricScorePill score={workingAnalysis.overall_score} />
                    </div>
                    <div className="space-y-2">
                      <div className="h-2 overflow-hidden rounded-full bg-muted/40">
                        <div
                          className={`h-full rounded-full ${overallBand.bar}`}
                          style={{ width: `${workingAnalysis.overall_score}%` }}
                        />
                      </div>
                      <p className="text-sm text-muted-foreground">
                        {overallBand.label} overall readiness based on the currently detected grant-writing issues.
                      </p>
                    </div>
                  </CardContent>
                </Card>
              );
            })()}

            {categoryCards.map((category) => {
              const band = scoreBand(category.score);
              return (
                <Card key={category.id} className={`border ${band.ring} bg-card/80 backdrop-blur-sm`}>
                  <CardContent className="space-y-4 p-5">
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                          {category.label}
                        </p>
                        <p className={`mt-2 text-3xl font-semibold ${band.accent}`}>{category.score}</p>
                      </div>
                      <MetricScorePill score={category.score} />
                    </div>
                    <div className="space-y-2">
                      <div className="h-2 overflow-hidden rounded-full bg-muted/40">
                        <div className={`h-full rounded-full ${band.bar}`} style={{ width: `${category.score}%` }} />
                      </div>
                      <p className="text-sm text-muted-foreground">
                        {category.issues} issue{category.issues === 1 ? "" : "s"} influencing this score.
                      </p>
                      {category.weakestMetrics.length ? (
                        <p className="text-xs text-muted-foreground">
                          Watch: {category.weakestMetrics.join(" · ")}
                        </p>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              );
            })}
          </div>

          <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_380px]">
            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">
                    Editable Draft
                  </p>
                  <h2 className="mt-1 text-3xl font-semibold text-foreground">Document Preview</h2>
                  <p className="mt-2 text-sm text-muted-foreground">
                    {workingAnalysis.extraction.preview_mode === "continuous"
                      ? "This is the editable working draft built from the uploaded file. Section grouping is approximate because extraction confidence is lower."
                      : "This is the editable working draft built from the uploaded file. Select an issue on the right to jump to the relevant section."}
                  </p>
                </div>
              </div>

              {workingAnalysis.extraction.warnings.length > 0 ? (
                <Card className="border-amber-500/30 bg-amber-950/10">
                  <CardContent className="space-y-2 p-4 text-sm text-amber-100">
                    <p className="font-medium">Extraction quality notes</p>
                    <ul className="space-y-1 text-amber-200/90">
                      {workingAnalysis.extraction.warnings.map((warning) => (
                        <li key={warning}>{warning}</li>
                      ))}
                    </ul>
                  </CardContent>
                </Card>
              ) : null}

              <Card className="border-primary/20 bg-card/60 backdrop-blur-sm">
                <CardContent className="p-4">
                  <div className="max-h-[78vh] overflow-y-auto rounded-[24px] border border-border/60 bg-white p-4">
                    <div className="mx-auto max-w-5xl space-y-10 rounded-[24px] border border-slate-200 bg-white px-8 py-8 shadow-[0_18px_40px_rgba(15,23,42,0.08)]">
                    {workingAnalysis.extraction.preview_mode === "continuous" ? (
                      <div className="scroll-mt-28">
                        <div className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4">
                          <h3 className="text-2xl font-semibold tracking-tight text-slate-900">Working draft text</h3>
                          <p className="mt-2 text-sm text-slate-600">
                            The uploaded file could not be split into clean sections, so the working draft is grouped into readable blocks for editing.
                          </p>
                        </div>
                        <div className="mt-6 space-y-8 text-slate-900">
                          {(continuousPreviewBlocks.length > 0
                            ? continuousPreviewBlocks
                            : [{ title: "Uploaded Draft", body: workingAnalysis.raw_preview_text || "No extracted text available." }]
                          ).map((block, blockIndex) => (
                            <div key={`continuous-${blockIndex}`} className="space-y-4">
                              <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
                                <p className="text-lg font-semibold text-slate-900">{block.title}</p>
                              </div>
                              <div className="space-y-5 text-[17px] leading-8 text-slate-800">
                                {block.body
                                  .split(/\n{2,}/)
                                  .filter((paragraph) => paragraph.trim())
                                  .map((paragraph, paragraphIndex) => (
                                    <p key={`continuous-${blockIndex}-${paragraphIndex}`}>{paragraph}</p>
                                  ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : sections.map((section, index) => {
                      const isActive = section.key === selectedSectionKey;
                      const sectionIssues =
                        selectedMetricIsActionable && selectedMetric && selectedMetric.linked_sections.includes(section.key)
                          ? selectedMetric.issues
                              .filter((issue) => issue.section_key === section.key)
                          : [];
                      const paragraphAnchors = sectionIssues
                        .map((issue) => resolveIssueEvidenceParagraph(section.body, issue))
                        .filter((item): item is string => Boolean(item));
                      const textAnchors = sectionIssues
                        .filter((issue) => !resolveIssueEvidenceParagraph(section.body, issue))
                        .map((issue) => sanitizeSnippet(issue.anchor_text || issue.excerpt))
                        .filter((item): item is string => Boolean(item));
                      return (
                        <div
                          key={section.key}
                          ref={(node) => {
                            sectionRefs.current[section.key] = node;
                          }}
                          className={`scroll-mt-28 ${index > 0 ? "mt-14 pt-12" : ""}`}
                        >
                          <div
                            onClick={() => {
                              setSections((current) =>
                                current.map((item) =>
                                  item.key === section.key
                                    ? { ...item, body: formatSectionBodyForPreview(item.body) }
                                    : item
                                )
                              );
                              setSelectedSectionKey(section.key);
                            }}
                            className={
                              isActive
                                ? "cursor-text rounded-2xl border border-cyan-200 bg-cyan-50 px-5 py-4"
                                : "cursor-pointer rounded-2xl border border-transparent px-5 py-4 hover:bg-slate-50"
                            }
                          >
                            <h3 className="text-[26px] font-semibold tracking-tight text-slate-900">{section.title}</h3>
                            {section.word_limit ? (
                              <div className="mt-3 flex flex-wrap gap-2">
                                <span className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600">
                                  Word limit: {section.word_limit} words
                                </span>
                              </div>
                            ) : null}
                            {isActive ? (
                              <p className="mt-3 text-sm text-slate-600">
                                Editing this section inline. Changes update the working draft immediately.
                              </p>
                            ) : (
                              <p className="mt-3 text-sm text-slate-500">
                                Click this section to edit it inline.
                              </p>
                            )}
                          </div>

                          {isActive ? (
                            <div className="mt-6 space-y-3">
                              <Textarea
                                value={section.body}
                                onChange={(event) => updateSectionBody(section.key, event.target.value)}
                                rows={Math.max(12, Math.ceil((section.body || "").length / 120))}
                                className="min-h-[320px] resize-y border-slate-300 bg-white text-[17px] leading-8 text-slate-800"
                              />
                            </div>
                          ) : (
                            <div className="mt-6 space-y-5 text-[17px] leading-8 text-slate-800">
                            {formatSectionBodyForPreview(section.body || "No extracted text available for this section.")
                              .split(/\n{2,}/)
                              .filter((paragraph) => paragraph.trim())
                              .map((paragraph, paragraphIndex) => {
                                  const highlighted = highlightText(paragraph, textAnchors);
                                  const paragraphHighlight = paragraphAnchors.some((anchor) =>
                                    paragraphMatchesAnchor(paragraph, anchor)
                                  );
                                  const fallbackHighlight =
                                    sectionIssues.some((issue) => issue.anchor_type === "section") &&
                                    paragraphIndex === 0 &&
                                    !looksQuestionLikeParagraph(paragraph) &&
                                    !highlighted.matched &&
                                    !paragraphHighlight;
                                  return (
                                    <p
                                      key={`${section.key}-${paragraphIndex}`}
                                      className={
                                        paragraphHighlight || fallbackHighlight
                                          ? "rounded-lg bg-rose-100 px-2 py-1 shadow-[0_0_0_1px_rgba(244,63,94,0.18)]"
                                          : undefined
                                      }
                                    >
                                      {highlighted.nodes}
                                    </p>
                                  );
                                })}
                            </div>
                          )}
                        </div>
                      );
                    })}
                    </div>
                  </div>
                </CardContent>
              </Card>
            </section>

            <aside className="space-y-4 xl:sticky xl:top-24 xl:self-start">
              <Card className="border-primary/20 bg-card/80 backdrop-blur-sm">
                <CardHeader>
                  <CardTitle className="text-base">Issues to Address</CardTitle>
                </CardHeader>
                <CardContent className="max-h-[68vh] space-y-4 overflow-y-auto pr-1">
                  {actionableIssueGroups.length > 0 ? (
                    <div className="space-y-3">
                      <p className="text-sm text-muted-foreground">
                        Select a flagged issue to jump to the linked section, review the evidence, and use AI suggestions without losing the draft context.
                      </p>
                      {actionableIssueGroups.map((group) => {
                        const groupSelectedIssue =
                          group.issues.find((item) => item.issue.issue_id === selectedIssueId) || null;
                        const groupIsSelected = selectedSectionKey === group.sectionKey;
                        const groupDefaultPrompt = buildSectionRewritePrompt({
                          sectionTitle: group.sectionTitle,
                          issues: group.issues.map((item) => ({
                            metricLabel: item.metricLabel,
                            message: item.issue.message,
                          })),
                        });
                        return (
                          <div
                            key={group.sectionKey}
                            className="rounded-2xl border border-rose-500/25 bg-rose-950/10 p-4"
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div>
                                <p className="text-sm font-semibold text-foreground">{group.sectionTitle}</p>
                                <p className="mt-1 text-xs text-muted-foreground">
                                  {group.issues.length} flagged issue{group.issues.length === 1 ? "" : "s"} in this section.
                                </p>
                              </div>
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => {
                                  setSections((current) =>
                                    current.map((section) =>
                                      section.key === group.sectionKey
                                        ? { ...section, body: formatSectionBodyForPreview(section.body) }
                                        : section
                                    )
                                  );
                                  setSelectedSectionKey(group.sectionKey);
                                  window.setTimeout(() => {
                                    sectionRefs.current[group.sectionKey]?.scrollIntoView({
                                      behavior: "smooth",
                                      block: "center",
                                    });
                                  }, 80);
                                }}
                              >
                                Jump to section
                              </Button>
                            </div>

                            <div className="mt-4 space-y-2">
                              {group.issues.map((item) => {
                                const isActive = selectedIssueId === item.issue.issue_id;
                                return (
                                  <div
                                    key={item.issue.issue_id}
                                    className={`rounded-xl border transition-colors ${
                                      isActive
                                        ? "border-primary/50 bg-primary/10"
                                        : "border-rose-500/20 bg-background/20"
                                    }`}
                                  >
                                    <button
                                      type="button"
                                      onClick={() => focusIssueContext(item.metricId, item.issue.issue_id)}
                                      className="w-full px-4 py-3 text-left"
                                    >
                                      <div className="flex items-center justify-between gap-3">
                                        <div className="flex items-center gap-2">
                                          <p className="text-sm font-semibold text-foreground">{item.metricLabel}</p>
                                          {isActive ? (
                                            <ChevronUp className="h-4 w-4 text-muted-foreground" />
                                          ) : (
                                            <ChevronDown className="h-4 w-4 text-muted-foreground" />
                                          )}
                                        </div>
                                        <span className="text-xs text-rose-200">{item.issue.confidence_score}% confidence</span>
                                      </div>
                                      <p className="mt-2 text-sm font-medium text-rose-100">
                                        {compactIssueText(item.issue.message, 140)}
                                      </p>
                                    </button>

                                    {isActive && selectedMetricIsActionable && selectedSection && selectedActionableIssue ? (
                                      <div className="space-y-4 border-t border-primary/20 px-4 py-4">
                                        <div className="rounded-2xl border border-primary/20 bg-primary/10 p-4">
                                          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-primary">
                                            Why this was flagged
                                          </p>
                                          <p className="mt-3 text-sm leading-6 text-foreground/90">
                                            {compactIssueText(selectedActionableIssue.message, 220)}
                                          </p>
                                        </div>

                                        <div className="rounded-2xl border border-rose-500/20 bg-rose-950/10 p-4">
                                          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-rose-300">
                                            Linked evidence
                                          </p>
                                          <p className="mt-3 text-sm leading-6 text-rose-100/90">
                                            {resolveLinkedEvidence({
                                              anchorText: selectedActionableIssue.anchor_text,
                                              excerpt: selectedActionableIssue.excerpt,
                                              message: selectedActionableIssue.message,
                                              recommendation: selectedActionableIssue.recommendation,
                                              resolvedParagraph: selectedIssueEvidenceParagraph,
                                              sectionTitle: selectedSection.title,
                                            })}
                                          </p>
                                        </div>
                                      </div>
                                    ) : null}
                                  </div>
                                );
                              })}
                            </div>

                            <div className="mt-5 rounded-2xl border border-primary/20 bg-background/20 p-4">
                                <div className="space-y-4 border-t border-primary/20 pt-4">
                                  <div className="rounded-2xl border border-border/70 bg-background/30 p-4">
                                    <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                                      Section tools
                                    </p>
                                    <p className="mt-2 text-sm text-muted-foreground">
                                      This rewrite action belongs to this section and stays outside the individual issue cards.
                                    </p>
                                  </div>

                                  <div className="rounded-2xl border border-border/70 bg-background/30 p-4">
                                  <p className="text-xs font-semibold uppercase tracking-[0.18em] text-primary">
                                    AI rewrite recommendation
                                  </p>
                                  <p className="mt-3 text-sm text-muted-foreground">
                                    Edit the draft directly on the left. Use this AI action when you want one targeted rewrite for the currently selected issue or section.
                                  </p>
                                  <Textarea
                                    value={groupIsSelected ? editorPrompt : groupDefaultPrompt}
                                    onFocus={() => {
                                      if (!groupIsSelected) {
                                        setSelectedSectionKey(group.sectionKey);
                                        setEditorPrompt(groupDefaultPrompt);
                                      }
                                    }}
                                    onChange={(event) => {
                                      if (!groupIsSelected) {
                                        setSelectedSectionKey(group.sectionKey);
                                      }
                                      setEditorPrompt(event.target.value);
                                    }}
                                    rows={3}
                                    className="mt-3 bg-background/60"
                                    placeholder="Describe how to improve this section."
                                  />
                                  <div className="mt-3 flex flex-wrap gap-2">
                                    <Button
                                      onClick={() => {
                                        if (!groupIsSelected) {
                                          setSelectedSectionKey(group.sectionKey);
                                          setEditorPrompt(groupDefaultPrompt);
                                          return;
                                        }
                                        rewriteMutation.mutate();
                                      }}
                                      disabled={rewriteMutation.isPending}
                                    >
                                      {rewriteMutation.isPending ? (
                                        <>
                                          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                                          Generating rewrite
                                        </>
                                      ) : (
                                        <>
                                          <Sparkles className="mr-2 h-4 w-4" />
                                          Generate AI suggestion
                                        </>
                                      )}
                                    </Button>
                                    <Button
                                      variant="outline"
                                      onClick={undoLastChange}
                                      disabled={sectionUndoStack.length === 0}
                                    >
                                      <Undo2 className="mr-2 h-4 w-4" />
                                      Undo
                                    </Button>
                                    <Button
                                      onClick={() => rerunAnalysis()}
                                      disabled={reanalyzeMutation.isPending}
                                      className="bg-emerald-600 text-white hover:bg-emerald-500"
                                    >
                                      <RefreshCcw className="mr-2 h-4 w-4" />
                                      {reanalyzeMutation.isPending ? "Re-checking" : "Re-check analysis"}
                                    </Button>
                                  </div>
                                  </div>

                                  {groupIsSelected && rewritePreview ? (
                                    <div className="rounded-2xl border border-primary/25 bg-primary/10 p-4">
                                      <p className="text-xs font-semibold uppercase tracking-[0.18em] text-primary">
                                        Suggested rewrite preview
                                      </p>
                                      <p className="mt-3 max-h-52 overflow-y-auto whitespace-pre-wrap text-sm text-foreground">
                                        {rewritePreview.text}
                                      </p>
                                      <div className="mt-3 flex flex-wrap gap-2">
                                        <Button size="sm" onClick={applyRewritePreview}>
                                          Apply suggestion
                                        </Button>
                                        <Button size="sm" variant="outline" onClick={() => setRewritePreview(null)}>
                                          Discard
                                        </Button>
                                      </div>
                                    </div>
                                  ) : null}
                                </div>
                              </div>
                          </div>
                        );
                      })}
                    </div>
                  ) : null}
                </CardContent>
              </Card>
            </aside>
          </div>
        </div>
      </main>
    </div>
  );
}
