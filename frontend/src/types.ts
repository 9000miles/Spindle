export type FrameworkStatus = 'missing' | 'valid' | 'invalid' | 'unavailable'

export interface Project {
  id: string
  name: string
  path: string
  managed: boolean
  created_at?: string
  framework_status: FrameworkStatus
  errors: string[]
}

export interface FrameworkProject {
  spindle_version: number
  id: string
  name: string
  artifact_roots: Record<string, string>
}

export interface OrganizationRole {
  id: string
  reports_to: string | null
  title: string
}

export interface Organization {
  version: number
  root: string
  roles: OrganizationRole[]
}

export interface RoleSummary {
  id: string
  title: string
  reports_to: string | null
  type: string
  name: string
  mission: string
  boundaries: {
    read?: string[]
    write?: string[]
  }
}

export interface FrameworkResult {
  status: FrameworkStatus
  errors: string[]
  project: FrameworkProject | null
  organization: Organization | null
  roles: RoleSummary[]
}

export interface CommanderResponse {
  session: {
    id: string
    project_id: string
    type: string
    created_at: string
    last_active_at: string
  }
  framework: FrameworkResult
  pending_proposal: Proposal | null
}

export interface ProposalFile {
  path: string
  content: string
}

export interface ProposalPayload {
  rationale: string
  scan?: {
    kind: string
    summary: string
    signals?: Record<string, unknown>
    top_level?: string[]
    files_scanned?: number
    truncated?: boolean
  }
  artifact_roots: Record<string, string>
  gitignore_entry: string
  files: ProposalFile[]
}

export type ProposalStatus = 'pending' | 'applied' | 'rejected' | 'failed'

export interface Proposal {
  id: string
  project_id: string
  type: 'framework_create' | 'framework_repair'
  payload: ProposalPayload
  edited_payload: ProposalPayload | null
  effective_payload: ProposalPayload
  diff: string
  status: ProposalStatus
  created_at: string
  edited_at: string | null
  decided_at: string | null
  applied_at: string | null
  reason: string | null
}

export interface DirectoryEntry {
  name: string
  path: string
}

export interface DirectoryListing {
  path: string
  parent: string | null
  roots: string[]
  directories: DirectoryEntry[]
}

export interface EventRecord {
  id: number
  project_id: string
  type: string
  payload: Record<string, unknown>
  created_at: string
}
