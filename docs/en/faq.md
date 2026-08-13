# FAQ

## Installation and authentication

### Empty model list during `/login`

If you see "No models available for the selected platform" error when running the `/login` (or `/setup`) command, it may be due to:

- **Invalid or expired API key**: Check if your API key is correct and still valid.
- **Network connection issues**: Confirm you can access the API service addresses (such as `api.kimi.com` or `api.moonshot.cn`).

### Invalid API key

Possible reasons for an invalid API key:

- **Key input error**: Check for extra spaces or missing characters.
- **Key expired or revoked**: Confirm the key status in the platform console.
- **Environment variable override**: Check if `KIMI_API_KEY` or `OPENAI_API_KEY` environment variables are overriding the key in the config file. You can run `echo $KIMI_API_KEY` to check.

### Membership expired or quota exhausted

If you're using the USTC Code platform, you can check your current quota and membership status with the `/usage` command. If the quota is exhausted or membership expired, you need to renew or upgrade at [USTC Code](https://ustc-code.com/coding).

## Interaction issues

### `cd` command doesn't work in shell mode

Executing the `cd` command in shell mode won't change USTC Code's working directory. This is because each shell command executes in an independent subprocess, and directory changes only take effect within that process.

If you need to change working directory:

- **Exit and restart**: Run the `ustc-code` command again in the target directory.
- **Use `--work-dir` flag**: Specify working directory at startup, like `ustc-code --work-dir /path/to/project`.
- **Use absolute paths in commands**: Execute commands with absolute paths directly, like `ls /path/to/dir`.

### Image paste fails

When using `Ctrl-V` to paste an image, if you see "Current model does not support image input", it means the current model doesn't support image input.

Solutions:

- **Switch to an image-capable model**: Use a model that supports the `image_in` capability.
- **Check clipboard content**: Make sure the clipboard contains actual image data, not just a file path to an image.

## MCP issues

### MCP server startup fails

After adding an MCP server, if tools aren't loaded or there are errors, it may be due to:

- **Command doesn't exist**: For stdio type servers, ensure the command (like `npx`) is in PATH. You can configure with an absolute path.
- **Configuration format error**: Check if `~/.ustc_code/mcp.json` is valid JSON. Run `ustc-code mcp list` to view current configuration.

Debugging steps:

```sh
# View configured servers
ustc-code mcp list

# Test if server is working
ustc-code mcp test <server-name>
```

### OAuth authorization fails

For MCP servers that require OAuth authorization (like Linear), if authorization fails:

- **Check network connection**: Ensure you can access the authorization server.
- **Re-authorize**: Run `ustc-code mcp auth <server-name>` to authorize again.
- **Reset authorization**: If authorization info is corrupted, run `ustc-code mcp reset-auth <server-name>` to clear it and retry.

### Header format error

When adding HTTP type MCP servers, header format should be `KEY: VALUE` (with a space after the colon). For example:

```sh
# Correct
ustc-code mcp add --transport http context7 https://mcp.context7.com/mcp --header "CONTEXT7_API_KEY: your-key"

# Wrong (missing space or using equals sign)
ustc-code mcp add --transport http context7 https://mcp.context7.com/mcp --header "CONTEXT7_API_KEY=your-key"
```

## Updates and upgrades

### macOS slow first run

macOS's Gatekeeper security mechanism checks new programs on first run, causing slow startup. Solutions:

- **Wait for check to complete**: Be patient on first run; subsequent launches will return to normal.
- **Add to Developer Tools**: Add your terminal application in "System Settings → Privacy & Security → Developer Tools".

### How to upgrade USTC Code

Use uv to upgrade to the latest version:

```sh
uv tool upgrade ustc-code --no-cache
```

Adding `--no-cache` ensures you get the latest version.

### How to disable auto-update check

If you don't want USTC Code to check for updates in the background, set the environment variable:

```sh
export USTC_CODE_ENABLE_AUTO_UPDATE=1
```

You can add this line to your shell configuration file (like `~/.zshrc` or `~/.bashrc`).
