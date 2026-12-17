# Reported to the platform after each apply (PUT /internal/domains/{id}/identity).
output "identities" {
  value = {
    for id, sp in databricks_service_principal.domain : id => { dev = { client_id = sp.application_id } }
  }
}
