/** Shapes of the platform console. The backend returns these on /api/platform. */

export interface TenantLimits {
  users: number | null
  storage_bytes: number | null
  monthly_tokens: number | null
  daily_messages: number | null
  agents: number | null
  knowledge_bases: number | null
}

export interface TenantOidc {
  issuer: string
  client_id: string
  /** The secret itself never comes back, only whether one is stored. */
  has_client_secret: boolean
  redirect_url: string
  admin_group: string
  scope: string
}

export interface TenantCounts {
  users: number
  agents: number
  knowledge_bases: number
  storage_bytes: number
}

export interface PlatformTenant {
  id: string
  slug: string
  name: string
  description: string
  status: 'active' | 'disabled'
  domains: string[]
  limits: TenantLimits
  oidc: TenantOidc
  counts: TenantCounts
  created_at: string
}

export interface TenantWrite {
  name?: string
  slug?: string
  description?: string
  domains?: string[]
  status?: 'active' | 'disabled'
  limits?: Partial<TenantLimits>
  oidc?: {
    issuer?: string
    client_id?: string
    client_secret?: string
    redirect_url?: string
    admin_group?: string
    scope?: string
  }
}
