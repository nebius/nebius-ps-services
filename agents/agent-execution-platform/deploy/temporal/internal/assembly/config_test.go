package assembly

import (
	"testing"

	"go.temporal.io/server/common/config"
	"go.temporal.io/server/common/dynamicconfig"
)

func validConfig() *config.Config {
	c := &config.Config{Services: map[string]config.Service{"frontend": {RPC: config.RPC{GRPCPort: 7233}}}}
	c.Global.TLS.Frontend.Server = config.ServerTLS{CertFile: "synthetic-cert", KeyFile: "synthetic-key", ClientCAFiles: []string{"synthetic-ca"}, RequireClientAuth: true}
	return c
}

func TestStartupBoundary(t *testing.T) {
	if e := Validate(validConfig(), "frontend"); e != nil {
		t.Fatal(e)
	}
	for _, service := range []string{"", "internal-frontend", "history", "matching", "worker", "frontend,history"} {
		t.Run(service, func(t *testing.T) {
			if Validate(validConfig(), service) == nil {
				t.Fatal("unsupported service")
			}
		})
	}
	for name, change := range map[string]func(*config.Config){
		"pprof":             func(c *config.Config) { c.Global.PProf.Port = 7936 },
		"debug_logs":        func(c *config.Config) { c.Log.Level = "debug" },
		"development_logs":  func(c *config.Config) { c.Log.Development = true },
		"unknown_log_level": func(c *config.Config) { c.Log.Level = "verbose" },
		"dynamic_file":      func(c *config.Config) { c.DynamicConfigClient = &dynamicconfig.FileBasedClientConfig{} },
		"http":              func(c *config.Config) { s := c.Services["frontend"]; s.RPC.HTTPPort = 7243; c.Services["frontend"] = s },
		"no_frontend":       func(c *config.Config) { delete(c.Services, "frontend") },
		"no_client_auth":    func(c *config.Config) { c.Global.TLS.Frontend.Server.RequireClientAuth = false },
		"no_cert":           func(c *config.Config) { c.Global.TLS.Frontend.Server.CertFile = "" },
		"no_key":            func(c *config.Config) { c.Global.TLS.Frontend.Server.KeyFile = "" },
		"no_client_ca":      func(c *config.Config) { c.Global.TLS.Frontend.Server.ClientCAFiles = nil },
		"insecure_host_override": func(c *config.Config) {
			c.Global.TLS.Frontend.PerHostOverrides = map[string]config.ServerTLS{"other.example": {}}
		},
	} {
		t.Run(name, func(t *testing.T) {
			c := validConfig()
			change(c)
			if Validate(c, "frontend") == nil {
				t.Fatal("unsafe configuration")
			}
		})
	}
	if Validate(nil, "frontend") == nil {
		t.Fatal("nil config")
	}
	for _, level := range []string{"", "info", "warn", "error"} {
		c := validConfig()
		c.Log.Level = level
		if Validate(c, "frontend") != nil {
			t.Fatal("ordinary log level rejected")
		}
	}
}

func TestFixedGlobalControls(t *testing.T) {
	c := FixedConfig().(dynamicconfig.StaticClient)
	if len(c) != 2 {
		t.Fatal("unexpected override")
	}
	if c[dynamicconfig.MakeKey("frontend.enableTokenNamespaceEnforcement")] != true || c[dynamicconfig.MakeKey("system.disableStreamingAuthorizer")] != false {
		t.Fatal("security control changed")
	}
	if len(c.GetValue(dynamicconfig.MakeKey("unrelated.setting"))) != 0 {
		t.Fatal("upstream default changed")
	}
	c[dynamicconfig.MakeKey("frontend.enableTokenNamespaceEnforcement")] = false
	if FixedConfig().(dynamicconfig.StaticClient)[dynamicconfig.MakeKey("frontend.enableTokenNamespaceEnforcement")] != true {
		t.Fatal("shared mutable config")
	}
}
