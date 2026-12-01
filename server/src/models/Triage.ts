import mongoose, { Schema, type InferSchemaType } from "mongoose";

export const STATUSES = [
  "running", // agent is working
  "awaiting_approval", // paused at the LangGraph interrupt, waiting for a human
  "posting", // human approved; agent is posting to the sandbox repo
  "posted",
  "post_failed",
  "rejected",
  "failed",
] as const;

const triageSchema = new Schema(
  {
    repo: { type: String, required: true },
    issueNumber: { type: Number, required: true },
    status: { type: String, enum: STATUSES, default: "running", index: true },
    issue: { type: Schema.Types.Mixed },
    candidates: { type: [Schema.Types.Mixed], default: [] },
    files: { type: [Schema.Types.Mixed], default: [] },
    result: { type: Schema.Types.Mixed },
    decision: { type: Schema.Types.Mixed },
    post: { type: Schema.Types.Mixed },
    trace: { type: [Schema.Types.Mixed], default: [] },
    outputPath: String,
    error: String,
  },
  { timestamps: true },
);

triageSchema.index({ createdAt: -1 });

export type TriageDoc = InferSchemaType<typeof triageSchema> & { _id: mongoose.Types.ObjectId };
export const Triage = mongoose.models.Triage || mongoose.model("Triage", triageSchema);
