//go:build windows && cgo && wiredtiger

package wiredtiger

import _ "embed"

// embeddedWiredTigerDLL holds the DLL produced by scripts/build_wiredtiger.py
// before compiling LionSQL. Generated native libraries are not stored in Git.
//
//go:embed lib/windows_amd64/wiredtiger.dll
var embeddedWiredTigerDLL []byte
