data "terraform_remote_state" "platform" {
  backend = "azurerm"
  config = {
    resource_group_name  = "dmplt-tfstate-rg"
    storage_account_name = "dmplttfstate"
    container_name       = "tfstate"
    key                  = "platform.tfstate"
    use_azuread_auth     = true
  }
}

data "terraform_remote_state" "data_plane" {
  backend = "azurerm"
  config = {
    resource_group_name  = "dmplt-tfstate-rg"
    storage_account_name = "dmplttfstate"
    container_name       = "tfstate"
    key                  = "data_plane.tfstate"
    use_azuread_auth     = true
  }
}
