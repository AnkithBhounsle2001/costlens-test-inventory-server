# Uploads the load generator's code after `terraform apply`; the app servers get theirs from cloud-init.
# Run it from this folder, signed in with `az login`, in the same terminal where you ran Terraform.
$ErrorActionPreference = "Stop"

$apps = terraform output -json function_apps | ConvertFrom-Json
$group = terraform output -raw resource_group
$build = Join-Path $PSScriptRoot "build"
New-Item -ItemType Directory -Force $build | Out-Null

foreach ($name in $apps.PSObject.Properties.Name) {
    $zip = Join-Path $build "$name.zip"
    if (Test-Path $zip) { Remove-Item $zip }
    # Only the app's own files; Azure installs the packages in requirements.txt (remote build).
    Get-ChildItem -File (Join-Path $PSScriptRoot "src\$name") | Compress-Archive -DestinationPath $zip
    az functionapp deployment source config-zip --resource-group $group --name $apps.$name --src $zip --build-remote true
    if ($LASTEXITCODE -ne 0) { throw "Uploading the $name app failed." }
}
