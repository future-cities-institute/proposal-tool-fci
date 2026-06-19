"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { AlertCircle, FileUp, Loader2, Paperclip, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { parseSupportingDocument, type ProjectProfile, type SupportingDocument } from "@/lib/api";

const schema = z.object({
  project_title: z.string().min(1, "Project title is required"),
  funding_opportunity: z.string().min(1, "Funding opportunity is required"),
  applicant_organization: z.string().min(1, "Applicant organization is required"),
  project_lead: z.string().min(1, "Project lead is required"),
  region: z.string().min(1, "Region is required"),
  project_summary: z.string().min(1, "Project summary is required"),
  problem_statement: z.string().min(1, "Problem / opportunity is required"),
  objectives: z.string().min(1, "Objectives are required"),
  target_beneficiaries: z.string().optional(),
  key_activities: z.string().optional(),
  deliverables: z.string().optional(),
  expected_outcomes: z.string().optional(),
  timeline: z.string().optional(),
  partners: z.string().optional(),
  requested_budget: z.coerce.number().min(1000).max(50_000_000),
  other_funding_sources: z.string().optional(),
  evaluation_plan: z.string().optional(),
  risks_mitigation: z.string().optional(),
  notes: z.string().optional(),
});

export type ProjectInfoFormValues = z.infer<typeof schema>;

export function ProjectInfoForm({
  onSubmit,
  isSubmitting,
  error,
  onBack,
}: {
  onSubmit: (values: ProjectProfile & { requested_budget: number }) => void;
  isSubmitting: boolean;
  error?: string;
  onBack: () => void;
}) {
  const [supportingDocs, setSupportingDocs] = useState<SupportingDocument[]>([]);
  const [supportingError, setSupportingError] = useState("");
  const [isParsingSupporting, setIsParsingSupporting] = useState(false);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<ProjectInfoFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      project_title: "",
      funding_opportunity: "",
      applicant_organization: "",
      project_lead: "",
      region: "",
      project_summary: "",
      problem_statement: "",
      objectives: "",
      target_beneficiaries: "",
      key_activities: "",
      deliverables: "",
      expected_outcomes: "",
      timeline: "",
      partners: "",
      requested_budget: undefined,
      other_funding_sources: "",
      evaluation_plan: "",
      risks_mitigation: "",
      notes: "",
    },
  });

  const supportingContext = supportingDocs
    .map((doc) => `Supporting document: ${doc.file_name}\n${doc.raw_text.slice(0, 4000)}`)
    .join("\n\n---\n\n");

  const loadDemoData = () => {
    reset({
      project_title: "AI for Government Innovation",
      funding_opportunity: "Google.com Impact Challenge",
      applicant_organization: "Future Cities Institute",
      project_lead: "Eryn Stewart",
      region: "Ontario",
      project_summary:
        "This project develops a suite of AI-powered tools to help municipalities make faster, more informed planning decisions related to housing, infrastructure, and growth. By integrating generative and agentic AI into existing planning workflows, the system enables real-time scenario modeling, streamlined approvals, and improved transparency for both decision-makers and the public. This matters because slow, fragmented decision-making is a key driver of housing unaffordability and infrastructure inefficiencies across Canada.",
      problem_statement:
        "Municipal decision-making is currently slow, siloed, and data-poor, limiting cities’ ability to respond effectively to housing and infrastructure challenges. Planners must navigate hundreds of disconnected plans and policies without tools to synthesize them into actionable insights, resulting in delayed approvals, inefficient resource allocation, and reduced public trust.",
      objectives:
        "Reduce development approval timelines through AI-assisted analysis\nEnable real-time scenario modeling for planning decisions\nImprove alignment across municipal plans and policies\nIncrease transparency and public understanding of planning trade-offs\nSupport data-driven, interdisciplinary decision-making across municipalities",
      target_beneficiaries:
        "Municipal planners and policy analysts\nCity council members and decision-makers\nDevelopers and infrastructure stakeholders\nResidents impacted by housing affordability and infrastructure decisions",
      key_activities:
        "Develop and deploy 3 AI tools (CED Tool, GMM, Approvals Platform)\nIntegrate municipal datasets (plans, bylaws, council records)\nConduct pilot testing across partner municipalities\nTrain planners and staff on tool usage\nEnable public-facing scenario visualization for engagement",
      deliverables:
        "CED Strategic Intelligence Tool\nGrowth Management Model (with Context Lens)\nAI-enabled Approvals Intelligence Platform\nIntegrated municipal data pipelines\nPublic-facing planning visualization interface",
      expected_outcomes:
        "Faster development approval timelines\nIncreased transparency in decision-making\nImproved alignment across municipal plans\nMore data-driven and consistent planning decisions\nBetter public engagement and understanding of trade-offs",
      timeline:
        "Month 0–6:\n\nTool development + data integration\nInitial pilots with Ottawa + partners\n\nMonth 6–18:\n\nIteration + scaling across municipalities\nStaff training + workflow integration\n\nMonth 18–36:\n\nFull deployment\nPublic engagement tools + scaling playbook",
      partners:
        "Municipal governments: Ottawa, Edmonton, Kitchener, Waterloo, Iqaluit, Region of Waterloo\nIndustry: REALPAC\nAcademic: University of Waterloo (FCI researchers, engineering + planning teams)",
      requested_budget: 1818000,
      other_funding_sources:
        "",
      evaluation_plan:
        "Reduction in approval timelines (pre vs post)\nNumber of scenarios modeled per decision\nCarbon + financial impact of planning decisions\nNumber of public engagements using tools\nObservational research on decision-making processes",
      risks_mitigation:
        "Risks:\n\nLow adoption by municipal staff\nData quality / integration challenges\nOver-reliance on AI outputs\n\nMitigation:\n\nHuman-in-the-loop decision-making\nGradual rollout with training\nUse existing municipal datasets\nEmbed tools into existing workflows",
      notes:
        "",
    });
    setSupportingDocs([]);
    setSupportingError("");
  };

  const handleSupportingFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setSupportingError("");
    setIsParsingSupporting(true);
    try {
      const nextDocs: SupportingDocument[] = [];
      for (const file of Array.from(files)) {
        if (!/\.(pdf|docx|txt)$/i.test(file.name)) {
          throw new Error("Supporting documents must be PDF, DOCX, or TXT files.");
        }
        const parsed = await parseSupportingDocument(file);
        nextDocs.push(parsed);
      }
      setSupportingDocs((prev) => [...prev, ...nextDocs]);
    } catch (err) {
      setSupportingError(err instanceof Error ? err.message : "Could not parse supporting documents.");
    } finally {
      setIsParsingSupporting(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Project info</CardTitle>
        <CardDescription>
          Enter the key project information needed to draft a strong, general-purpose grant proposal for FCI.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form
          onSubmit={handleSubmit((values) => {
            onSubmit({
              ...values,
              supporting_context: supportingContext,
              supporting_documents: supportingDocs,
            });
          })}
          className="space-y-6"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="project_title">Project title *</Label>
              <Input id="project_title" {...register("project_title")} placeholder="Enter project title." />
              {errors.project_title && <p className="text-sm text-destructive">{errors.project_title.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="funding_opportunity">Funding opportunity *</Label>
              <Input id="funding_opportunity" {...register("funding_opportunity")} placeholder="Enter grant program or call name." />
              {errors.funding_opportunity && <p className="text-sm text-destructive">{errors.funding_opportunity.message}</p>}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="applicant_organization">Applicant organization *</Label>
              <Input id="applicant_organization" {...register("applicant_organization")} placeholder="Enter applicant organization." />
              {errors.applicant_organization && <p className="text-sm text-destructive">{errors.applicant_organization.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="project_lead">Project lead *</Label>
              <Input id="project_lead" {...register("project_lead")} placeholder="Enter project lead or contact." />
              {errors.project_lead && <p className="text-sm text-destructive">{errors.project_lead.message}</p>}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="region">Region *</Label>
              <Input id="region" {...register("region")} placeholder="Enter geography, province, or operating region." />
              {errors.region && <p className="text-sm text-destructive">{errors.region.message}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="requested_budget">Requested funding ($) *</Label>
              <Input id="requested_budget" type="number" {...register("requested_budget")} min={1000} max={50000000} step={0.01} />
              {errors.requested_budget && <p className="text-sm text-destructive">{errors.requested_budget.message}</p>}
            </div>
          </div>

          <FieldBlock id="project_summary" label="Project summary *" register={register} error={errors.project_summary?.message} rows={3} placeholder="Summarize the project in plain language, including what will be delivered and why it matters." />
          <FieldBlock id="problem_statement" label="Problem / opportunity *" register={register} error={errors.problem_statement?.message} rows={3} placeholder="Describe the problem, need, or opportunity this proposal addresses." />
          <FieldBlock id="objectives" label="Objectives *" register={register} error={errors.objectives?.message} rows={3} placeholder="Describe the main objectives this grant will help achieve." />

          <div className="grid gap-4 sm:grid-cols-2">
            <FieldBlock id="target_beneficiaries" label="Target users / beneficiaries" register={register} error={errors.target_beneficiaries?.message} rows={3} placeholder="Who will benefit from this project?" />
            <FieldBlock id="key_activities" label="Key activities" register={register} error={errors.key_activities?.message} rows={3} placeholder="List the main activities or workstreams." />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <FieldBlock id="deliverables" label="Deliverables" register={register} error={errors.deliverables?.message} rows={3} placeholder="What specific outputs will be produced?" />
            <FieldBlock id="expected_outcomes" label="Expected outcomes" register={register} error={errors.expected_outcomes?.message} rows={3} placeholder="What results or changes should the project create?" />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <FieldBlock id="timeline" label="Timeline" register={register} error={errors.timeline?.message} rows={2} placeholder="Include major phases, milestones, or timing." />
            <FieldBlock id="partners" label="Partners / collaborators" register={register} error={errors.partners?.message} rows={2} placeholder="List any partners and their roles." />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <FieldBlock id="other_funding_sources" label="Other funding sources" register={register} error={errors.other_funding_sources?.message} rows={2} placeholder="Describe co-funding, in-kind support, or partner contributions." />
            <FieldBlock id="evaluation_plan" label="Evaluation / measurement plan" register={register} error={errors.evaluation_plan?.message} rows={2} placeholder="How will success be measured and reported?" />
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <FieldBlock id="risks_mitigation" label="Risks / mitigation" register={register} error={errors.risks_mitigation?.message} rows={2} placeholder="List key implementation risks and how they will be managed." />
            <FieldBlock id="notes" label="Extra notes" register={register} error={errors.notes?.message} rows={2} placeholder="Any extra context the AI should consider while drafting." />
          </div>

          <div className="space-y-3 rounded-xl border border-dashed border-primary/30 bg-primary/5 p-4">
            <div className="flex items-start justify-between gap-4">
              <div>
                <p className="font-medium text-foreground">Upload supporting documents</p>
                <p className="text-sm text-muted-foreground">
                  Add optional PDFs, DOCX files, or TXT notes to help curate the draft content for each proposal section. Uploaded documents are treated as the highest-priority factual source during generation.
                </p>
              </div>
              {isParsingSupporting && <Loader2 className="h-4 w-4 animate-spin text-primary" />}
            </div>

            <input
              id="supporting-documents"
              type="file"
              accept=".pdf,.docx,.txt"
              multiple
              className="hidden"
              onChange={(event) => void handleSupportingFiles(event.target.files)}
            />
            <Button
              type="button"
              variant="outline"
              onClick={() => document.getElementById("supporting-documents")?.click()}
              disabled={isSubmitting || isParsingSupporting}
            >
              <FileUp className="mr-2 h-4 w-4" />
              {isParsingSupporting ? "Parsing files..." : "Upload supporting documents"}
            </Button>

            {supportingError && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/50 bg-destructive/10 p-3 text-sm text-destructive">
                <AlertCircle className="h-4 w-4 shrink-0" />
                {supportingError}
              </div>
            )}

            {supportingDocs.length > 0 && (
              <div className="space-y-2">
                {supportingDocs.map((doc, index) => (
                  <div key={`${doc.file_name}-${index}`} className="flex items-center justify-between rounded-lg border border-border bg-card px-3 py-2">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <Paperclip className="h-4 w-4 text-primary" />
                      <span className="font-medium text-foreground">{doc.file_name}</span>
                      <span className="text-muted-foreground">{doc.raw_text.length.toLocaleString()} chars extracted</span>
                      <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
                        {doc.extraction_confidence || "unknown"} extraction
                      </span>
                      {typeof doc.section_count === "number" && (
                        <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
                          {doc.section_count} sections
                        </span>
                      )}
                      {typeof doc.prompt_count === "number" && doc.prompt_count > 0 && (
                        <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted-foreground">
                          {doc.prompt_count} prompts
                        </span>
                      )}
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      onClick={() => setSupportingDocs((prev) => prev.filter((_, docIndex) => docIndex !== index))}
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/50 bg-destructive/10 p-3 text-sm text-destructive">
              <AlertCircle className="h-4 w-4 shrink-0" />
              {error}
            </div>
          )}

          <div className="flex gap-3">
            <Button type="button" variant="secondary" onClick={loadDemoData} disabled={isSubmitting}>
              Load demo data
            </Button>
            <Button type="button" variant="outline" onClick={onBack} disabled={isSubmitting}>
              Back
            </Button>
            <Button type="submit" disabled={isSubmitting || isParsingSupporting}>
              {isSubmitting ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Generating proposal...
                </>
              ) : (
                "Generate proposal"
              )}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function FieldBlock({
  id,
  label,
  register,
  error,
  rows,
  placeholder,
}: {
  id: keyof ProjectInfoFormValues;
  label: string;
  register: ReturnType<typeof useForm<ProjectInfoFormValues>>["register"];
  error?: string;
  rows: number;
  placeholder: string;
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Textarea id={id} {...register(id)} rows={rows} placeholder={placeholder} spellCheck={true}/>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
