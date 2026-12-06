// aep-temporal-server is the initial C-08 frontend-only Temporal assembly.
package main

import (
	"context"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"syscall"

	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/access"
	"github.com/nebius/nebius-ps-services/agents/agent-execution-platform/deploy/temporal/internal/assembly"
	"go.temporal.io/server/common/authorization"
	"go.temporal.io/server/common/config"
	"go.temporal.io/server/temporal"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func run() error {
	var configPath, policyPath, pinPath, service string
	flag.StringVar(&configPath, "config", "", "Upstream Temporal server configuration file")
	flag.StringVar(&policyPath, "policy", "", "Absolute protected immutable policy path")
	flag.StringVar(&pinPath, "policy-sha256-file", "", "Separate protected installation SHA-256 pin file")
	flag.StringVar(&service, "service", "frontend", "Service selection (only frontend supported)")
	flag.Parse()
	if flag.NArg() != 0 || configPath == "" || policyPath == "" || pinPath == "" || service != "frontend" {
		return fmt.Errorf("startup_arguments_invalid")
	}
	p, err := access.Load(policyPath, pinPath)
	if err != nil {
		return err
	}
	cfg, err := config.Load(config.WithConfigFile(configPath))
	if err != nil {
		return fmt.Errorf("server_configuration_invalid")
	}
	if err := assembly.Validate(cfg, service); err != nil {
		return err
	}
	gate := access.New(p)
	s, err := temporal.NewServer(
		temporal.WithConfig(cfg), temporal.ForServices([]string{"frontend"}),
		temporal.WithDynamicConfigClient(assembly.FixedConfig()),
		temporal.WithClaimMapper(func(*config.Config) authorization.ClaimMapper { return gate }),
		temporal.WithAuthorizer(gate),
	)
	if err != nil {
		return fmt.Errorf("server_construction_failed")
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	if err := s.Start(); err != nil {
		return fmt.Errorf("server_start_failed")
	}
	<-ctx.Done()
	if err := s.Stop(); err != nil {
		return fmt.Errorf("server_stop_failed")
	}
	return nil
}
