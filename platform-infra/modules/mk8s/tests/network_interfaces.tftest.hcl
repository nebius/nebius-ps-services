mock_provider "nebius" {
  mock_data "nebius_vpc_v1_network" {
    defaults = { parent_id = "project-test" }
  }
  mock_data "nebius_vpc_v1_subnet" {
    defaults = {
      parent_id  = "project-test"
      network_id = "vpcnetwork-test"
    }
  }
}

run "explicit_interfaces_are_passed_through" {
  command = plan

  variables {
    cluster = {
      parent_id       = "project-test"
      cluster_name    = "test"
      network_id      = "vpcnetwork-test"
      subnet_id       = "vpcsubnet-test"
      k8s_version     = "1.34"
      public_endpoint = false
    }
    node_groups = {
      first = {
        platform = "cpu-d3", preset = "32vcpu-128gb", node_count = 1
        network_interfaces = [
          { subnet_id = "vpcsubnet-explicit", public_ip_address = null }
        ]
      }
      second = {
        platform = "cpu-d3", preset = "32vcpu-128gb", node_count = 1
        network_interfaces = [
          { subnet_id = "vpcsubnet-test", public_ip_address = null }
        ]
      }
    }
  }

  assert {
    condition     = local.node_group_network_interfaces["first"][0].subnet_id == "vpcsubnet-explicit"
    error_message = "Explicit network interfaces must be passed through unchanged."
  }
}

run "derived_interfaces_use_the_cluster_subnet" {
  command = plan

  variables {
    cluster = {
      parent_id       = "project-test"
      cluster_name    = "test"
      network_id      = "vpcnetwork-test"
      subnet_id       = "vpcsubnet-test"
      k8s_version     = "1.34"
      public_endpoint = false
    }
    node_groups = {
      private = {
        platform = "cpu-d3", preset = "32vcpu-128gb", node_count = 1, public_ips = false
      }
      public = {
        platform = "cpu-d3", preset = "32vcpu-128gb", node_count = 1, public_ips = true
      }
    }
  }

  assert {
    condition     = local.node_group_network_interfaces["private"][0].subnet_id == "vpcsubnet-test"
    error_message = "A group without explicit interfaces must use the cluster subnet."
  }
  assert {
    condition     = can(local.node_group_network_interfaces["public"][0].public_ip_address)
    error_message = "A public group must request a public IP address."
  }
}
