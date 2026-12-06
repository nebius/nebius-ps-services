// Package assembly selects the supported frontend-only upstream extensions.
package assembly

import (
	"errors"

	"go.temporal.io/server/common/config"
	"go.temporal.io/server/common/dynamicconfig"
)

func Validate(cfg *config.Config, service string) error {
	if service != "frontend" {
		return errors.New("service_not_supported")
	}
	if cfg == nil || cfg.DynamicConfigClient != nil {
		return errors.New("dynamic_config_not_supported")
	}
	if cfg.Log.Development || cfg.Global.PProf.Port != 0 {
		return errors.New("logging_mode_not_supported")
	}
	switch cfg.Log.Level {
	case "", "info", "warn", "error":
	default:
		return errors.New("logging_mode_not_supported")
	}
	frontend, ok := cfg.Services["frontend"]
	if !ok || frontend.RPC.HTTPPort != 0 {
		return errors.New("frontend_http_not_supported")
	}
	if !validTLS(cfg.Global.TLS.Frontend.Server) {
		return errors.New("frontend_mtls_required")
	}
	for _, override := range cfg.Global.TLS.Frontend.PerHostOverrides {
		if !validTLS(override) {
			return errors.New("frontend_mtls_required")
		}
	}
	return nil
}

func validTLS(t config.ServerTLS) bool {
	return t.RequireClientAuth && (t.CertFile != "" || t.CertData != "") && (t.KeyFile != "" || t.KeyData != "") && (len(t.ClientCAFiles) != 0 || len(t.ClientCAData) != 0)
}

// Each server receives its own map. The assembly never exposes or modifies it
// after construction; unrelated settings resolve to upstream defaults.
func FixedConfig() dynamicconfig.Client {
	return dynamicconfig.StaticClient{
		dynamicconfig.EnableTokenNamespaceEnforcement.Key(): true,
		dynamicconfig.DisableStreamingAuthorizer.Key():      false,
	}
}
