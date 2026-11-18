'use client'

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useTranslation } from 'react-i18next'
import {
  AlertCircle,
  ArrowRight,
  BadgeCheck,
  Calendar,
  Check,
  CheckCircle,
  Copy,
  Folder,
  Info,
  KeyRound,
  LogIn,
  Router,
  Save,
  ShieldAlert,
  ShieldCheck,
  Users,
  UserPlus,
} from 'lucide-react'
import { useRouter } from 'next/navigation'

import { apiFetch, requestJson, requestVoid } from '@/shared/api/client'
import { SettingsPageHeader } from '@/components/settings/shared'
import { SettingRow, SettingSection, inputClass } from '@/components/settings/shared'
import Button from '@/components/ui/Button'
import { Toggle } from '@/components/settings/Toggle'

type ProvisioningState = {
  provisioning_completed: boolean
  steps: Record<string, boolean>
  deployment_profile: string | null
  enforcement_mode: string | null
}

type LicenseView = {
  license_id: string
  organization_id: string
  organization_name: string
  plan: string
  deployment: string
  status: string
  reason: string
  issued_at: string | null
  not_before: string | null
  expires_at: string | null
  max_users: number
  seats_used: number
  seats_available: number
  features: string[]
  grace_period_days: number
  valid_until: string | null
  verified_at: string | null
}

type LicenseConfig = {
  enforcement_mode: 'permissive' | 'enforced'
  emergency_kill_switch: boolean
  generation_admin_enabled: boolean
  deployment_profile: string | null
  provisioning_completed: boolean
}

type InstallationView = {
  installation_id: string
}

const SETUP_STEPS: string[] = [
  'installation_initialized',
  'administrator_created',
  'license_activated',
  'features_entitled',
  'provider_configured',
  'provider_connectivity_tested',
  'model_permissions_assigned',
  'first_learner_provisioned',
]

const STEP_LABELS: Record<string, string> = {
  installation_initialized: 'Installation initialized',
  administrator_created: 'First administrator created',
  license_activated: 'License activated',
  features_entitled: 'Feature entitlements active',
  provider_configured: 'AI provider configured',
  provider_connectivity_tested: 'Provider connectivity tested',
  model_permissions_assigned: 'Model permissions assigned',
  first_learner_provisioned: 'First learner provisioned',
}

const STEP_DESCRIPTIONS: Record<string, string> = {
  installation_initialized:
    'A stable installation identity was created for this Lernfaro instance.',
  administrator_created:
    'The first organization administrator account was established.',
  license_activated:
    'A signed Lernfaro license was imported and verified.',
  features_entitled:
    'The license grants the features this organization is entitled to use.',
  provider_configured:
    'An AI provider was configured through Settings > Language models.',
  provider_connectivity_tested:
    'The provider connection was tested successfully.',
  model_permissions_assigned:
    'Approved model profiles are authorized for generation.',
  first_learner_provisioned:
    'At least one learner account was created within the licensed seat limit.',
}

const PROFILE_LABELS: Record<string, string> = {
  development: 'Development',
  legacy_compatibility: 'Legacy compatibility',
  production_self_hosted: 'Customer self-hosted',
  production_dedicated: 'Lernfaro-managed dedicated',
}

export default function SetupWizardSection() {
  const { t, i18n } = useTranslation()
  const router = useRouter()
  const [state, setState] = useState<ProvisioningState | null>(null)
  const [license, setLicense] = useState<LicenseView | null>(null)
  const [config, setConfig] = useState<LicenseConfig | null>(null)
  const [installationId, setInstallationId] = useState<string>('')
  const [error, setError] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [adminCreating, setAdminCreating] = useState(false)
  const [bootstrapping, setBootstrapping] = useState(false)
  const adminUsername = useRef<HTMLInputElement | null>(null)
  const adminPassword = useRef<HTMLInputElement | null>(null)
  const bootstrapToken = useRef<HTMLInputElement | null>(null)

  const load = useCallback(async () => {
    setError('')
    try {
      const [st, lic, cfg, inst] = await Promise.all([
        requestJson<{ state: ProvisioningState }>(
          '/api/settings/provisioning/status',
          { scope: 'settings' },
        ),
        // The endpoint returns `{ license: ... }`; unwrap it or every field
        // below reads undefined and the page crashes rendering entitlements.
        requestJson<{ license: LicenseView }>('/api/settings/license', {
          scope: 'settings',
        }),
        requestJson<{ config: LicenseConfig }>(
          '/api/settings/license/config',
          { scope: 'settings' },
        ),
        requestJson<InstallationView>(
          '/api/settings/license/installation-id',
          { scope: 'settings' },
        ),
      ])
      setState(st.state)
      setLicense(lic.license)
      setConfig(cfg.config)
      setInstallationId(inst.installation_id)
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t('Unable to load setup status.'),
      )
    } finally {
      setLoading(false)
    }
  }, [t])

  useEffect(() => {
    void load()
  }, [load])

  const stepDone = useCallback(
    (step: string) => state?.steps[step] ?? false,
    [state],
  )

  const completedCount = useMemo(
    () =>
      Object.values(state?.steps ?? {}).filter(Boolean).length,
    [state?.steps],
  )

  const createAdmin = async () => {
    const username = adminUsername.current?.value.trim() ?? ''
    const password = adminPassword.current?.value ?? ''
    const token = bootstrapToken.current?.value.trim() ?? ''
    if (!username || !password) {
      setError(t('Enter a username and password.'))
      return
    }
    // When no administrator exists yet and auth is enabled, a one-time
    // bootstrap token is required to authorize first-admin creation.
    if (!state?.steps.administrator_created && !token) {
      setError(t('Enter the bootstrap token shown at first startup.'))
      return
    }
    setError('')
    setAdminCreating(true)
    try {
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
      }
      if (token) {
        headers['X-Bootstrap-Token'] = token
      }
      await requestJson<{ user: any }>('/api/settings/provisioning/admin', {
        method: 'POST',
        headers,
        body: JSON.stringify({ username, password, role: 'admin' }),
        scope: 'settings',
      })
      adminUsername.current!.value = ''
      adminPassword.current!.value = ''
      bootstrapToken.current!.value = ''
      await load()
    } catch (cause) {
      const apiErr = cause as { message?: string; status?: number }
      setError(
        apiErr.message
          ? apiErr.message
          : cause instanceof Error
            ? cause.message
            : t('Unable to create the administrator account.'),
      )
    } finally {
      setAdminCreating(false)
    }
  }

  const completeSetup = async () => {
    if (!config) return
    setError('')
    setSaving(true)
    try {
      const profile = config.deployment_profile ?? 'legacy_compatibility'
      await requestVoid('/api/settings/provisioning/complete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ deployment_profile: profile }),
        scope: 'settings',
      })
      await load()
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t('Unable to complete setup.'),
      )
    } finally {
      setSaving(false)
    }
  }

  const copyInstallationId = async () => {
    await navigator.clipboard.writeText(installationId)
  }

  const goToLicense = () => router.push('/settings/license')
  const goToProviderSettings = () => router.push('/settings#llm')

  const statusTone = (status: string) => {
    switch (status) {
      case 'valid':
        return 'text-emerald-700 dark:text-emerald-400'
      case 'expired_grace_period':
      case 'expired_read_only':
      case 'not_yet_valid':
        return 'text-amber-700 dark:text-amber-400'
      case 'invalid_signature':
      case 'installation_mismatch':
      case 'seat_limit_reached':
      case 'unsupported_license_version':
        return 'text-red-700 dark:text-red-400'
      default:
        return 'text-[var(--muted-foreground)]'
    }
  }

  const statusLabel = (status: string) => {
    switch (status) {
      case 'valid':
        return t('Valid')
      case 'not_yet_valid':
        return t('Not yet valid')
      case 'expired_grace_period':
        return t('Expired (grace period)')
      case 'expired_read_only':
        return t('Expired (read-only)')
      case 'invalid_signature':
        return t('Invalid signature')
      case 'installation_mismatch':
        return t('Installation mismatch')
      case 'seat_limit_reached':
        return t('Seat limit reached')
      case 'unsupported_license_version':
        return t('Unsupported license version')
      default:
        return t('Unlicensed')
    }
  }

  const statusIcon = (status: string) => {
    switch (status) {
      case 'valid':
        return <ShieldCheck className="h-4 w-4" />
      case 'invalid_signature':
      case 'installation_mismatch':
      case 'seat_limit_reached':
      case 'unsupported_license_version':
      case 'expired_read_only':
        return <ShieldAlert className="h-4 w-4" />
      default:
        return <AlertCircle className="h-4 w-4" />
    }
  }

  return (
    <div className="pb-8">
      <SettingsPageHeader
        title={t('Setup')}
        description={t(
          'First-run provisioning: organization identity, administrator, license, and AI provider.',
        )}
      />

      {loading && (
        <div className="h-64 flex items-center justify-center text-[var(--muted-foreground)]">
          {t('Loading setup status…')}
        </div>
      )}

      {!loading && (
        <>
          {error && (
            <div
              role="alert"
              className="mb-5 flex items-center justify-between rounded-lg bg-[var(--destructive)]/5 px-3 py-2 text-xs text-[var(--destructive)]"
            >
              <span>{error}</span>
            </div>
          )}

          {/* Installation */}
          <SettingSection title={t('Installation')} description={t('One installation per customer organization.')}>
            <div className="border border-[var(--border)]/50 rounded-lg p-4">
              <div className="flex items-center gap-3 mb-1">
                <Folder className="h-4 w-4 text-[var(--muted-foreground)]" />
                <span className="font-medium">{t('Installation identifier')}</span>
              </div>
              <div className="flex items-center gap-2 border border-[var(--border)] rounded-lg p-2.5 text-[12px] font-mono text-[var(--muted-foreground)] bg-[var(--background)]/50 mb-3">
                <span title={installationId}>{installationId}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => void copyInstallationId()}
                  aria-label={t('Copy installation identifier')}
                >
                  <Copy className="h-3.5 w-3.5" />
                </Button>
              </div>
              <SettingRow
                title={t('Deployment profile')}
                control={
                  <select
                    className="border border-[var(--border)] rounded-md bg-[var(--background)]/40 px-3 py-2 text-[12px] text-[var(--foreground)] focus:ring-[var(--ring)]"
                    disabled={
                      saving ||
                      state?.provisioning_completed ||
                      config?.deployment_profile === 'production_self_hosted' ||
                      config?.deployment_profile === 'production_dedicated'
                    }
                    onChange={e => {
                      if (!config) return
                      setConfig({
                        ...config,
                        deployment_profile: e.target.value as
                          | 'development'
                          | 'legacy_compatibility'
                          | 'production_self_hosted'
                          | 'production_dedicated',
                      })
                    }}
                  >
                    <option value="development">{t('Development')}</option>
                    <option value="legacy_compatibility">{t('Legacy compatibility')}</option>
                    <option value="production_self_hosted">{t('Customer self-hosted')}</option>
                    <option value="production_dedicated">{t('Lernfaro-managed dedicated')}</option>
                  </select>
                }
                description={t(
                  'Production profiles enforce the license by default and are locked after provisioning. Existing installations keep their current enforcement mode.',
                )}
              />
              <SettingRow
                title={t('Enforcement mode')}
                control={
                  <span className="text-[12px] font-medium capitalize">
                    {config?.enforcement_mode ?? '—'}
                    {config?.deployment_profile === 'production_self_hosted' ||
                    config?.deployment_profile === 'production_dedicated'
                      ? ' · ' + t('locked')
                      : ''}
                  </span>
                }
                description={t(
                  'Permissive tracks the license without gating generation. Enforced requires a valid licensed feature for every generation. Production installations cannot be downgraded to permissive.',
                )}
              />
            </div>
          </SettingSection>

          {/* Administrator */}
          <SettingSection title={t('First administrator')} description={t('Establish the organization administrator through the existing authentication system.')}>
            <div className="border border-[var(--border)]/50 rounded-lg p-4">
              {!state?.steps.administrator_created && (
                <>
                  {state?.provisioning_completed ? (
                    <div className="text-[12px] text-[var(--muted-foreground)]">
                      {t('Provisioning is already complete. First administrator cannot be created.')}
                    </div>
                  ) : (
                    <>
                      {!state?.steps.administrator_created && config?.enforcement_mode === 'enforced' && (
                        <div className="mb-3 p-3 rounded-lg border border-[var(--border)]/50 bg-[var(--muted-foreground)]/10 text-[12px]">
                          <ShieldAlert className="mt-0.5 shrink-0 h-3.5 w-3.5 text-[var(--destructive)]" />
                          <span className="ml-1">
                            {t('This installation enforces license verification. A one-time bootstrap token is required to create the first administrator.')}
                          </span>
                        </div>
                      )}
                      <div className="mb-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div>
                          <label htmlFor="setup-admin-username" className="text-[12px] font-medium text-[var(--foreground)] block mb-1">
                            {t('Username')}
                          </label>
                          <input
                            id="setup-admin-username"
                            ref={adminUsername}
                            type="text"
                            autoComplete="off"
                            className={`
                              ${inputClass}
                              border border-[var(--border)] rounded-md bg-[var(--background)]/40 px-3 py-2 text-[12px] text-[var(--foreground)] focus:ring-[var(--ring)]
                            `}
                            placeholder={t('admin')}
                            disabled={adminCreating || Boolean(state?.steps.administrator_created)}
                          />
                        </div>
                        <div>
                          <label htmlFor="setup-admin-password" className="text-[12px] font-medium text-[var(--foreground)] block mb-1">
                            {t('Password')}
                          </label>
                          <input
                            id="setup-admin-password"
                            ref={adminPassword}
                            type="password"
                            autoComplete="new-password"
                            className={`
                              ${inputClass}
                              border border-[var(--border)] rounded-md bg-[var(--background)]/40 px-3 py-2 text-[12px] text-[var(--foreground)] focus:ring-[var(--ring)]
                            `}
                            placeholder={t('••••••••')}
                            disabled={adminCreating || Boolean(state?.steps.administrator_created)}
                          />
                        </div>
                      </div>
                      <div className="mb-3">
                        <label htmlFor="setup-bootstrap-token" className="text-[12px] font-medium text-[var(--foreground)] block mb-1">
                          {t('Bootstrap token')}
                        </label>
                        <input
                          id="setup-bootstrap-token"
                          ref={bootstrapToken}
                          type="text"
                          autoComplete="off"
                          className={`
                            ${inputClass}
                            border border-[var(--border)] rounded-md bg-[var(--background)]/40 px-3 py-2 text-[12px] text-[var(--foreground)] focus:ring-[var(--ring)]
                            font-mono
                          `}
                          placeholder={t('st-bootstrap-…')}
                          disabled={
                            adminCreating ||
                            Boolean(state?.steps.administrator_created) ||
                            config?.enforcement_mode !== 'enforced'
                          }
                        />
                        <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
                          {t('One-time token shown at first backend startup. Expires after 30 minutes.')}
                        </p>
                      </div>
                      <Button
                        type="button"
                        onClick={() => void createAdmin()}
                        disabled={
                          adminCreating ||
                          Boolean(state?.steps.administrator_created) ||
                          !adminUsername.current?.value.trim() ||
                          !adminPassword.current?.value ||
                          (config?.enforcement_mode === 'enforced' && !bootstrapToken.current?.value.trim())
                        }
                        loading={adminCreating}
                        icon={<UserPlus className="h-3.5 w-3.5" />}
                      >
                        {t('Create administrator')}
                      </Button>
                      <p className="mt-2 text-[12px] text-[var(--muted-foreground)]">
                        {t(
                          'The first account is granted administrator privileges. Seat limits from the active license apply.',
                        )}
                      </p>
                    </>
                  )}
                </>
              )}
              {state?.steps.administrator_created && (
                <div className="flex items-center gap-2 text-[12px] text-emerald-700 dark:text-emerald-400">
                  <CheckCircle className="h-4 w-4" />
                  <span>{t('Administrator created.')}</span>
                </div>
              )}
            </div>
          </SettingSection>

          {/* License */}
          <SettingSection title={t('License')} description={t('Import and activate the signed Lernfaro license issued by your license administrator.')}>
            {license ? (
              <div className="border border-[var(--border)]/50 rounded-lg p-4">
                <div className="flex items-center gap-3 mb-3">
                  {statusIcon(license.status)}
                  <span className={`font-medium ${statusTone(license.status)}`}>
                    {statusLabel(license.status)}
                  </span>
                  {license.status === 'valid' && (
                    <BadgeCheck className="ml-auto h-3 w-3" />
                  )}
                </div>
                {license.organization_name && (
                  <div className="mb-1 flex items-center gap-2 text-[12px] text-[var(--muted-foreground)]">
                    <KeyRound className="h-3.5 w-3.5 shrink-0" />
                    <span>{license.organization_name}</span>
                  </div>
                )}
                <SettingRow
                  title={t('Plan')}
                  control={<span className="text-[12px]">{license.plan}</span>}
                />
                <SettingRow
                  title={t('Deployment')}
                  control={<span className="text-[12px] capitalize">{license.deployment}</span>}
                />
                <SettingRow
                  title={t('Expires at')}
                  control={
                    <span className="text-[12px]">{license.expires_at ?? t('Never')}</span>
                  }
                />
                <SettingRow
                  title={t('Seats')}
                  control={
                    <span className="text-[12px] font-medium">
                      {license.seats_used} / {license.max_users}
                    </span>
                  }
                  description={t(
                    '{{remaining}} of {{max}} seats remain.',
                    { remaining: license.seats_available, max: license.max_users },
                  )}
                />
                <SettingRow
                  title={t('Features')}
                  control={
                    <span className="text-[12px]">
                      {(license.features ?? []).join(', ') || t('None')}
                    </span>
                  }
                />
                <div className="mt-3 flex items-center gap-2">
                  <Button
                    type="button"
                    onClick={() => void goToLicense()}
                    variant="ghost"
                    size="sm"
                  >
                    <ArrowRight className="h-3.5 w-3.5" />
                    {t('Open license page')}
                  </Button>
                </div>
              </div>
            ) : (
              <div className="border border-[var(--border)]/50 rounded-lg p-4 text-[var(--muted-foreground)]">
                {t('No license activated yet.')}
              </div>
            )}
          </SettingSection>

          {/* AI provider */}
          <SettingSection title={t('AI provider')} description={t('Configure the organization\'s AI provider through the existing Lernfaro language model settings. Lernfaro does not pay for inference.')}>
            <div className="border border-[var(--border)]/50 rounded-lg p-4">
              <p className="mb-3 text-[12px] text-[var(--muted-foreground)]">
                {t(
                  'Provider credentials and API credits are owned by the customer organization. Lernfaro never sees or stores your provider API key.',
                )}
              </p>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  onClick={() => void goToProviderSettings()}
                  variant="ghost"
                  icon={<Router className="h-3.5 w-3.5" />}
                >
                  {t('Open language model settings')}
                </Button>
                <Button
                  type="button"
                  onClick={() => void goToLicense()}
                  variant="ghost"
                  size="sm"
                  disabled={!license || license.status !== 'valid'}
                >
                  {t('Review license entitlements')}
                </Button>
              </div>
              <p className="mt-3 text-[12px] text-[var(--muted-foreground)]">
                {t(
                  'A configured provider does not grant access to unlicensed Lernfaro features, and a valid license does not supply AI inference credits.',
                )}
              </p>
            </div>
          </SettingSection>

          {/* Setup completion */}
          <SettingSection title={t('Setup completion')} description={t('Essential setup steps before learners can use Lernfaro.')}>
            <div className="space-y-2">
              {SETUP_STEPS.map(step => (
                <div
                  key={step}
                  className="flex items-start gap-3 rounded-lg border border-[var(--border)]/50 p-3"
                >
                  {stepDone(step) ? (
                    <CheckCircle className="mt-0.5 shrink-0 h-5 w-5 text-emerald-600 dark:text-emerald-400" />
                  ) : (
                    <Calendar className="mt-0.5 shrink-0 h-5 w-5 text-[var(--muted-foreground)]" />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium text-[var(--foreground)]">
                      {t(STEP_LABELS[step])}
                    </div>
                    <p className="text-[12px] text-[var(--muted-foreground)]">
                      {t(STEP_DESCRIPTIONS[step])}
                    </p>
                  </div>
                  {stepDone(step) && <BadgeCheck className="shrink-0 h-3 w-3 text-emerald-600" />}
                </div>
              ))}
              <div className="mt-4 pt-3 border-t border-[var(--border)]/50 flex items-center justify-between">
                <span className="text-sm font-medium">
                  {t('{{done}} of {{total}} steps complete', {
                    done: completedCount,
                    total: SETUP_STEPS.length,
                  })}
                </span>
                <Button
                  type="button"
                  onClick={() => void completeSetup()}
                  disabled={
                    saving ||
                    !state ||
                    !SETUP_STEPS.every(s => Boolean(state?.steps[s])) ||
                    state.provisioning_completed
                  }
                  loading={saving}
                  icon={<Save className="h-3.5 w-3.5" />}
                >
                  {state?.provisioning_completed
                    ? t('Setup complete')
                    : t('Complete setup')}
                </Button>
              </div>
              {state?.provisioning_completed && (
                <p className="mt-2 flex items-center gap-1 text-[12px] text-emerald-700 dark:text-emerald-400">
                  <CheckCircle className="h-3.5 w-3.5" />
                  {t('Provisioning complete. Learners can begin using Lernfaro.')}
                </p>
              )}
            </div>
          </SettingSection>

          <InfoSection />
        </>
      )}
    </div>
  )
}

function InfoSection() {
  const { t } = useTranslation()
  return (
    <SettingSection title={t('How licensing works')} description={t('Lernfaro licenses the software; you configure and pay for your own AI provider.')}>
      <div className="grid gap-3 sm:grid-cols-2 text-[12px]">
        <div className="flex items-start gap-2">
          <Info className="mt-0.5 shrink-0 h-4 w-4 text-[var(--muted-foreground)]" />
          <div>
            <p className="font-medium">{t('Lernfaro controls')}</p>
            <p className="text-[var(--muted-foreground)]">
              {t('Who is licensed and which features are entitled.')}
            </p>
          </div>
        </div>
        <div className="flex items-start gap-2">
          <Info className="mt-0.5 shrink-0 h-4 w-4 text-[var(--muted-foreground)]" />
          <div>
            <p className="font-medium">{t('Lernfaro controls')}</p>
            <p className="text-[var(--muted-foreground)]">
              {t('Which AI providers and models the organization configures.')}
            </p>
          </div>
        </div>
        <div className="flex items-start gap-2">
          <Info className="mt-0.5 shrink-0 h-4 w-4 text-[var(--muted-foreground)]" />
          <div>
            <p className="font-medium">{t('You control')}</p>
            <p className="text-[var(--muted-foreground)]">
              {t('Your provider account, API credentials and inference costs.')}
            </p>
          </div>
        </div>
      </div>
    </SettingSection>
  )
}
