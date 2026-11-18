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
  ArrowRight,
  Check,
  Clipboard,
  Copy,
  KeyRound,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
} from 'lucide-react'

import { apiFetch, requestJson, requestVoid } from '@/shared/api/client'
import { SettingsPageHeader } from '@/components/settings/shared'
import { SettingRow, SettingSection } from '@/components/settings/shared'
import Button from '@/components/ui/Button'
import { Toggle } from '@/components/settings/Toggle'

type LicenseStatus =
  | 'unlicensed'
  | 'valid'
  | 'not_yet_valid'
  | 'expired_grace_period'
  | 'expired_read_only'
  | 'invalid_signature'
  | 'installation_mismatch'
  | 'seat_limit_reached'
  | 'unsupported_license_version'

interface LicenseView {
  license_id: string
  organization_id: string
  organization_name: string
  plan: string
  deployment: string
  status: LicenseStatus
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

interface LicenseConfig {
  enforcement_mode: 'permissive' | 'enforced'
  emergency_kill_switch: boolean
  generation_admin_enabled: boolean
}

const STATUS_LABELS: Record<LicenseStatus, string> = {
  unlicensed: 'Unlicensed',
  valid: 'Valid',
  not_yet_valid: 'Not yet valid',
  expired_grace_period: 'Expired (grace period)',
  expired_read_only: 'Expired (read-only)',
  invalid_signature: 'Invalid signature',
  installation_mismatch: 'Installation mismatch',
  seat_limit_reached: 'Seat limit reached',
  unsupported_license_version: 'Unsupported license version',
}

const STATUS_TONE: Record<LicenseStatus, string> = {
  unlicensed: 'text-[var(--muted-foreground)]',
  valid: 'text-emerald-700 dark:text-emerald-400',
  not_yet_valid: 'text-amber-700 dark:text-amber-400',
  expired_grace_period: 'text-amber-700 dark:text-amber-400',
  expired_read_only: 'text-amber-700 dark:text-amber-400',
  invalid_signature: 'text-red-700 dark:text-red-400',
  installation_mismatch: 'text-red-700 dark:text-red-400',
  seat_limit_reached: 'text-red-700 dark:text-red-400',
  unsupported_license_version: 'text-red-700 dark:text-red-400',
}

const STATUS_ICONS: Record<LicenseStatus, React.ReactNode> = {
  unlicensed: <ShieldOff className="h-4 w-4" />,
  valid: <ShieldCheck className="h-4 w-4" />,
  not_yet_valid: <ShieldAlert className="h-4 w-4" />,
  expired_grace_period: <ShieldAlert className="h-4 w-4" />,
  expired_read_only: <ShieldAlert className="h-4 w-4" />,
  invalid_signature: <ShieldAlert className="h-4 w-4" />,
  installation_mismatch: <ShieldAlert className="h-4 w-4" />,
  seat_limit_reached: <ShieldAlert className="h-4 w-4" />,
  unsupported_license_version: <ShieldAlert className="h-4 w-4" />,
}

export default function LicenseSettingsPage() {
  const { t, i18n } = useTranslation()
  const [license, setLicense] = useState<LicenseView | null>(null)
  const [config, setConfig] = useState<LicenseConfig | null>(null)
  const [installationId, setInstallationId] = useState<string>('')
  const [error, setError] = useState<string>('')
  const [saving, setSaving] = useState(false)
  const [activating, setActivating] = useState(false)
  const [configSaving, setConfigSaving] = useState(false)
  const [lastActivated, setLastActivated] = useState<string | null>(null)
  const licenseText = useRef<HTMLTextAreaElement | null>(null)

  const load = useCallback(async () => {
    setError('')
    try {
      const [lic, cfg, inst] = await Promise.all([
        requestJson<{ license: LicenseView }>('/api/settings/license', {
          scope: 'settings',
        }),
        requestJson<{ config: LicenseConfig }>(
          '/api/settings/license/config',
          { scope: 'settings' },
        ),
        requestJson<{ installation_id: string }>(
          '/api/settings/license/installation-id',
          { scope: 'settings' },
        ),
      ])
      setLicense(lic.license)
      setConfig(cfg.config)
      setInstallationId(inst.installation_id)
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t('Unable to load license status.'),
      )
    }
  }, [t])

  useEffect(() => {
    void load()
  }, [load])

  const formatted = useMemo(() => {
    if (!license?.expires_at) return ''
    const parsed = new Date(license.expires_at)
    if (Number.isNaN(parsed.getTime())) return ''
    return parsed.toLocaleString(
      i18n.language?.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en-US',
      { dateStyle: 'medium', timeStyle: 'short' },
    )
  }, [license?.expires_at, i18n.language])

  const activate = async (raw: string) => {
    setError('')
    setActivating(true)
    try {
      let artifact: unknown
      try {
        artifact = JSON.parse(raw)
      } catch {
        setError(t('The license artifact is not valid JSON.'))
        return
      }
      const response = await apiFetch('/api/settings/license/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ artifact }),
      })
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        const detail = body?.detail ?? {}
        setError(
          typeof detail.message === 'string' && detail.message.trim()
            ? detail.message
            : t('License activation was refused.'),
        )
        return
      }
      const result = await response.json()
      setLastActivated(result.license?.license_id ?? '')
      licenseText.current!.value = ''
      await load()
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t('License activation failed.'),
      )
    } finally {
      setActivating(false)
    }
  }

  const saveConfig = async () => {
    if (!config) return
    setError('')
    setConfigSaving(true)
    try {
      await requestVoid('/api/settings/license/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config),
        scope: 'settings',
      })
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t('Unable to save license configuration.'),
      )
    } finally {
      setConfigSaving(false)
    }
  }

  const copyInstallationId = async () => {
    await navigator.clipboard.writeText(installationId)
  }

  const statusRow = (
    <SettingSection title={t('License status')}>
      <div className="border border-[var(--border)]/50 rounded-lg p-4">
        <div className="flex items-center gap-3 mb-1">
          {STATUS_ICONS[license?.status ?? 'unlicensed']}
          <span
            className={`font-medium ${STATUS_TONE[license?.status ?? 'unlicensed']}`}
          >
            {t(STATUS_LABELS[license?.status ?? 'unlicensed'])}
          </span>
        </div>
        {license && license.organization_name && (
          <div className="mb-1 flex items-center gap-2 text-[12.5px] text-[var(--muted-foreground)]">
            <KeyRound className="h-3.5 w-3.5 shrink-0" />
            <span>{license.organization_name}</span>
          </div>
        )}
        {license && license.plan && (
          <div className="mb-3 flex items-center gap-2 text-[12.5px] text-[var(--muted-foreground)]">
            <span>{t('Plan')}</span>
            <span className="ml-auto font-medium">{license.plan}</span>
          </div>
        )}
        {license && (
          <>
            <SettingRow
              title={t('Organization')}
              control={
                <span className="text-[12.5px]">{license.organization_id}</span>
              }
            />
            <SettingRow
              title={t('Deployment')}
              control={
                <span className="text-[12.5px] capitalize">{license.deployment}</span>
              }
            />
            <SettingRow
              title={t('Expires at')}
              control={
                <span className="text-[12.5px]">
                  {license.expires_at ? formatted : t('Never')}
                </span>
              }
            />
            <SettingRow
              title={t('Grace period')}
              control={
                <span className="text-[12.5px]">
                  {`${license.grace_period_days} ${t('days')}`}
                </span>
              }
            />
            <SettingRow
              title={t('Seats')}
              control={
                <span className="text-[12.5px] font-medium">
                  {license.seats_used} / {license.max_users}
                </span>
              }
              description={t(
                '{{remaining}} of {{max}} seats remain.',
                { remaining: license.seats_available, max: license.max_users },
              )}
            />
          </>
        )}
        {error && (
          <div className="mt-3 flex items-start gap-2 border-l-2 border-red-500/70 py-1 pl-3 text-[12.5px] leading-relaxed text-red-600 dark:text-red-400">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
      </div>
    </SettingSection>
  )

  return (
    <div className="pb-8">
      <SettingsPageHeader
        title={t('License')}
        description={t(
          'Lernfaro software license, seat entitlements, and feature access.',
        )}
      />

      {license ? statusRow : null}

      <SettingSection title={t('Installation identifier')}>
        <p className="mb-3 text-[12.5px] leading-relaxed text-[var(--muted-foreground)]">
          {t(
            'A license is bound to this installation. Copy this identifier when asking Lernfaro to issue a license for this installation.',
          )}
        </p>
        <div className="flex items-center gap-2 border border-[var(--border)] rounded-lg p-2.5 text-[12.5px] font-mono text-[var(--muted-foreground)] bg-[var(--background)]/50">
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
      </SettingSection>

      <SettingSection title={t('Activate a license')}>
        <p className="mb-3 text-[12.5px] leading-relaxed text-[var(--muted-foreground)]">
          {t(
            'Paste the signed license artifact issued by your Lernfaro license administrator. The signature is verified before anything is installed, and an invalid artifact never replaces a valid active license.',
          )}
        </p>
        <div className="mb-3">
          <label htmlFor="license-artifact" className="text-[12px] font-medium text-[var(--foreground)] mb-1 block">
            {t('License artifact')}
          </label>
          <textarea
            id="license-artifact"
            ref={licenseText}
            className="block w-full rounded-md border border-[var(--border)] bg-[var(--background)]/40 px-3 py-2 text-[12px] font-mono text-[var(--foreground)] ring-1 ring-transparent focus:ring-[var(--ring)]"
            rows={6}
            placeholder={t('Paste the signed license JSON here…')}
            disabled={activating}
          />
        </div>
        <Button
          type="button"
          onClick={() => {
            const raw = licenseText.current?.value.trim() ?? ''
            if (!raw) {
              setError(t('Paste a license artifact first.'))
              return
            }
            void activate(raw)
          }}
          disabled={activating || !licenseText.current?.value.trim()}
          loading={activating}
          icon={<ArrowRight className="h-3.5 w-3.5" />}
        >
          {lastActivated ? t('Activated') : t('Activate license')}
        </Button>
        {lastActivated && (
          <p className="mt-2 flex items-center gap-1 text-[12px] text-emerald-700 dark:text-emerald-400">
            <Check className="h-3.5 w-3.5" />
            {t('License {{id}} activated.', { id: lastActivated })}
          </p>
        )}
      </SettingSection>

      <SettingSection title={t('Generation enforcement')}>
        <p className="mb-3 text-[12.5px] leading-relaxed text-[var(--muted-foreground)]">
          {t(
            'When enforcement is on, Lernfaro generation additionally requires a valid, installed license with the requested feature entitlement. When off, the existing provider configuration governs generation unchanged.',
          )}
        </p>
        {config && (
          <>
            <SettingRow
              title={t('Enforcement mode')}
              description={t(
                'Permissive shows the license but does not gate generation. Enforced requires a valid licensed feature for every generation.',
              )}
              control={
                <select
                  value={config.enforcement_mode}
                  onChange={(e) =>
                    setConfig({
                      ...config,
                      enforcement_mode: e.target.value as
                        | 'permissive'
                        | 'enforced',
                    })
                  }
                  className="border border-[var(--border)] rounded-md bg-[var(--background)]/40 px-3 py-2 text-[12px] text-[var(--foreground)] focus:ring-[var(--ring)]"
                  disabled={configSaving}
                >
                  <option value="permissive">{t('Permissive')}</option>
                  <option value="enforced">{t('Enforced')}</option>
                </select>
              }
            />
            <SettingRow
              title={t('Emergency kill switch')}
              description={t(
                'Forces all Lernfaro generation OFF regardless of license or provider state.',
              )}
              control={
                <Toggle
                  checked={config.emergency_kill_switch}
                  onChange={(checked: boolean) =>
                    setConfig({ ...config, emergency_kill_switch: checked })
                  }
                  disabled={configSaving}
                />
              }
            />
            <SettingRow
              title={t('Administrator generation enablement')}
              description={t(
                'Whether the organization administrator has enabled Lernfaro generation.',
              )}
              control={
                <Toggle
                  checked={config.generation_admin_enabled}
                  onChange={(checked: boolean) =>
                    setConfig({ ...config, generation_admin_enabled: checked })
                  }
                  disabled={configSaving}
                />
              }
            />
            <Button
              type="button"
              onClick={() => void saveConfig()}
              disabled={configSaving}
              loading={configSaving}
            >
              {t('Save configuration')}
            </Button>
          </>
        )}
      </SettingSection>

      {error && (
        <div className="mt-4 flex items-start gap-2 border-l-2 border-red-500/70 py-1 pl-3 text-[12.5px] leading-relaxed text-red-600 dark:text-red-400">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
    </div>
  )
}
