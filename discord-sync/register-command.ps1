# Adds /sync-enemies and /sync-places to your Discord app (run once). Asks for the app id and bot token; nothing is saved.
$app = Read-Host "Application ID (Developer Portal > General Information)"
$tok = Read-Host "Bot token (Developer Portal > Bot > Reset Token)" -AsSecureString
$plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($tok))
# Everyone may run it: it only copies the pin, and only members who can pin messages can change the list.
$body = '[{"name":"sync-enemies","description":"Copy the pinned enemy list to every OVERVIEW//GHOST","default_member_permissions":null,"contexts":[0]},{"name":"sync-places","description":"Copy the pinned place codes to every tribe OVERVIEW//GHOST","default_member_permissions":null,"contexts":[0]}]'
Invoke-RestMethod -Method Put -Uri "https://discord.com/api/v10/applications/$app/commands" `
  -Headers @{ Authorization = "Bot $plain" } -UserAgent "DiscordBot (https://github.com/Straelyn/Overview-Ghost, 1.0)" -ContentType "application/json" -Body $body | Select-Object name, id
