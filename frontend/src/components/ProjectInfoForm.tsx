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
      requested_budget: 250000,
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
      project_title: "PAPER Platform Deployment and Capacity Building",
      funding_opportunity: "Innovation and Demonstration Stream",
      applicant_organization: "Future Cities Institute",
      project_lead: "Dr. Maya Thompson",
      region: "Ontario",
      project_summary:
        "Deploy a practical planning automation platform that helps municipalities and institutional partners prepare retrofit plans, scope pilot projects, and coordinate implementation decisions.",
      problem_statement:
        "Project teams and municipal partners are facing fragmented planning data, inconsistent implementation workflows, and limited internal capacity to convert retrofit opportunities into fundable project plans.",
      objectives:
        "Launch the platform, pilot the workflow with partner organizations, and produce repeatable planning templates that improve project readiness for future funding rounds.",
      target_beneficiaries:
        "Municipal partners, institutional infrastructure teams, mission-driven organizations, and project managers responsible for retrofit planning.",
      key_activities:
        "Configure the platform, conduct discovery workshops, prepare planning templates, run pilot implementations, and document a standard operating workflow for future use.",
      deliverables:
        "Configured platform, planning templates, pilot implementation summaries, partner training sessions, and a final implementation playbook.",
      expected_outcomes:
        "Better project readiness, clearer funding applications, faster proposal development, and stronger implementation coordination across participating teams.",
      timeline:
        "Q3 2026 setup, Q4 2026 pilot delivery, Q1 2027 evaluation and refinement.",
      partners:
        "Municipal pilot partners, technical implementation advisors, and an evaluation partner supporting outcomes measurement.",
      requested_budget: 450000,
      other_funding_sources:
        "In-kind staff time from FCI and technical contributions from implementation partners.",
      evaluation_plan:
        "Track number of planning packages completed, partner satisfaction, implementation readiness milestones, and quality of submitted funding materials.",
      risks_mitigation:
        "Mitigate onboarding delays through phased rollout, templated implementation support, and monthly milestone reviews.",
      notes:
        "Emphasize practical implementation value, repeatability, and long-term fit for future infrastructure and innovation grant programs.",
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
              <Input id="requested_budget" type="number" {...register("requested_budget")} min={1000} max={50000000} step={1000} />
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
      <Textarea id={id} {...register(id)} rows={rows} placeholder={placeholder} />
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
