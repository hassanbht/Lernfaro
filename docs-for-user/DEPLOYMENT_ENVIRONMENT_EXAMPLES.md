# SmartTutor Deployment Environment Examples

This file documents the environment configuration for the three supported
deployment modes. Copy the relevant section into your deployment's environment
or settings files. Never commit real API keys, production signing private keys
or passwords — use placeholders.

The settings live in ``data/user/settings/`` (``system.json``, ``auth.json``,
``integrations.json``, ``model_catalog.json``) and are exported to the process
environment by the backend entrypoint/launcher. ``.env`` files at the project
root are intentionally ignored.

-------------------------------------------------------------------------------

## 1. Development (local development only)

Use this for developing SmartTutor itself. License enforcement is permissive:
the license is tracked and shown but generation is governed by the existing
``configured-llm`` environment-variable gate. No customer data should be
processed in this mode.

``data/user/settings/system.json``::

    {
      "version": 1,
      "backend_port": 8001,
      "frontend_port": 3782,
      "cors_origin": "",
      "cors_origins": [],
      "next_public_api_base": "",
      "next_public_api_base_external": "",
      "disable_ssl_verify": false,
      "sandbox_allow_subprocess": true,
      "security_guard": { "enabled": false }
    }

``data/user/settings/auth.json``::

    {
      "version": 1,
      "enabled": false,
      "username": "admin",
      "password_hash": "",
      "token_expire_hours": 24,
      "cookie_secure": false,
      "private_login_hosts": []
    }

``data/user/settings/integrations.json``::

    {
      "version": 2,
      "pocketbase_url": "",
      "pocketbase_port": 8090,
      "pocketbase_external_url": "",
      "pocketbase_admin_email": "",
      "pocketbase_admin_password": "",
      "turn_coordination": {
        "backend": "memory",
        "redis_url": "",
        "key_prefix": "deeptutor",
        "lease_ttl_seconds": 30,
        "renew_interval_seconds": 10,
        "recovery_interval_seconds": 10,
        "stream_retention_seconds": 86400
      }
    }

Environment variables (optional overrides)::

    ENVIRONMENT=development
    DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
    DEEPTUTOR_IGNORE_PROCESS_ENV_OVERRIDES=0

Run::

    python -m deeptutor.cli start        # or: deeptutor start
    # backend: http://127.0.0.1:8001
    # frontend: http://127.0.0.1:3782

-------------------------------------------------------------------------------

## 2. Customer self-hosted (production)

The customer operates the installation on its infrastructure. License
enforcement is **enforced** by default: premium SmartTutor features require a
valid, activated license with the requested feature entitlement.

``data/user/settings/system.json``::

    {
      "version": 1,
      "backend_port": 8001,
      "frontend_port": 3782,
      "cors_origin": "https://your-domain.example.com",
      "cors_origins": ["https://your-domain.example.com"],
      "next_public_api_base": "https://your-domain.example.com:8001",
      "next_public_api_base_external": "",
      "disable_ssl_verify": false,
      "sandbox_allow_subprocess": true,
      "security_guard": {
        "enabled": true,
        "rate_limit": 300,
        "rate_limit_window": 60,
        "trusted_proxies": ["127.0.0.1", "::1"],
        "exempt_ips": ["127.0.0.1", "::1"],
        "whitelist": [],
        "blacklist": []
      }
    }

``data/user/settings/auth.json``::

    {
      "version": 1,
      "enabled": true,
      "username": "",
      "password_hash": "",
      "token_expire_hours": 24,
      "cookie_secure": true,
      "private_login_hosts": []
    }

License deployment configuration (set via the Setup page or API)::

    {
      "enforcement_mode": "enforced",
      "emergency_kill_switch": false,
      "generation_admin_enabled": true,
      "deployment_profile": "production_self_hosted",
      "provisioning_completed": true
    }

Environment variables::

    ENVIRONMENT=production
    DEEPTUTOR_PRODUCT_AUDIENCE=adults_only
    DEEPTUTOR_IGNORE_PROCESS_ENV_OVERRIDES=1
    PUID=1000              # host UID that owns ./data (Unraid/NAS bind mounts)
    PGID=1000              # host GID that owns ./data

Docker::

    docker build -t deeptutor:local .
    docker run -p 127.0.0.1:8001:8001 -p 127.0.0.1:3782:3782 \
      -v deeptutor-data:/app/data \
      -e ENVIRONMENT=production \
      -e PUID=1000 -e PGID=1000 \
      deeptutor:local

Or with Compose::

    python scripts/docker_compose.py up -d

-------------------------------------------------------------------------------

## 3. SmartTutor-managed dedicated (production)

A dedicated installation operated for one customer organization. Same enforced
license policy as self-hosted. The infrastructure is managed by the deployment
operator according to the agreed service arrangement.

Settings are identical to customer self-hosted, with
``deployment_profile`` set to ``production_dedicated``::

    {
      "enforcement_mode": "enforced",
      "emergency_kill_switch": false,
      "generation_admin_enabled": true,
      "deployment_profile": "production_dedicated",
      "provisioning_completed": true
    }

The customer configures its own AI provider through Settings > Language models
and owns its provider credentials and AI consumption costs. SmartTutor does not
pay for inference.

-------------------------------------------------------------------------------

## Provider configuration (all modes)

Provider credentials are configured through the existing DeepTutor Settings
page (Language models), stored in ``data/user/settings/model_catalog.json``.
They are never part of the license and never written to license records.

Example (illustrative — use a real provider endpoint)::

    {
      "version": 1,
      "connections": [
        {
          "id": "conn-001",
          "provider": "openai",
          "name": "Organization OpenAI",
          "api_key": "sk-...",
          "base_url": "https://api.openai.com/v1",
          "api_version": "",
          "extra_headers": {}
        }
      ],
      "services": {
        "llm": {
          "active_profile_id": "profile-001",
          "active_model_id": "model-001",
          "profiles": [
            {
              "id": "profile-001",
              "name": "Production LLM",
              "connection_id": "conn-001",
              "binding": "openai",
              "api_key": "sk-...",
              "base_url": "https://api.openai.com/v1",
              "models": [
                {
                  "id": "model-001",
                  "name": "gpt-4o-mini",
                  "model": "gpt-4o-mini",
                  "capabilities": { "json_output": true }
                }
              ]
            }
          ]
        }
      }
    }

The secret value ``***`` is used as a placeholder on read so credentials are
never sent to the browser.

-------------------------------------------------------------------------------

## Emergency kill switch

The deployment-level emergency kill switch forces ALL SmartTutor generation
OFF regardless of license, feature entitlement, admin enablement or provider
state. It always takes precedence.

Set via the Setup page (Generation enforcement section) or API::

    PUT /api/settings/license/config
    { "emergency_kill_switch": true }

A normal organization administrator CANNOT override a centrally imposed
emergency shutdown.

-------------------------------------------------------------------------------

## License enforcement mode migration

Existing installations (upgraded to this phase) keep ``permissive`` enforcement
unless the operator explicitly changes it. New commercial installations
(provisioned with ``production_self_hosted`` or ``production_dedicated``)
default to ``enforced``.

To migrate an existing installation to enforced::

    PUT /api/settings/license/config
    { "enforcement_mode": "enforced" }

Never enable production generation automatically just because a native
provider happens to be configured. The ``configured-llm`` environment gate is
preserved for backward compatibility.
