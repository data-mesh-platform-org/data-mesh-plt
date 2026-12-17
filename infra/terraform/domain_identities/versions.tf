terraform {
  required_version = ">= 1.6"
  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.146"
    }
    http = {
      source  = "hashicorp/http"
      version = "~> 3.4"
    }
  }
}
