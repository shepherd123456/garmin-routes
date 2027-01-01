import { Compass, Moon, Sun, Upload } from "lucide-react"
import { NavLink, Outlet } from "react-router"
import { Button, Toaster } from "@ui"
import { AppShell, type NavItem } from "web-kit/shell"
import { usePublicMode } from "@/lib/queries"
import { useThemeSync } from "./hooks/useThemeSync"

export function Layout() {
  const { resolvedTheme, toggleTheme } = useThemeSync()
  const isPublic = usePublicMode()
  const themeLabel =
    resolvedTheme === "dark" ? "Přepnout na světlý režim" : "Přepnout na tmavý režim"

  const items: NavItem[] = [
    { to: "/", label: "Generovat", icon: Compass, end: true },
    { to: "/upload", label: "Nahrát běh", icon: Upload, show: !isPublic },
  ]

  return (
    <>
      <AppShell
        brand={{ label: "garmin-routes" }}
        items={items}
        actions={
          <>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={toggleTheme}
              aria-label={themeLabel}
              title={themeLabel}
            >
              {resolvedTheme === "dark" ? (
                <Sun className="size-4" aria-hidden="true" />
              ) : (
                <Moon className="size-4" aria-hidden="true" />
              )}
            </Button>
          </>
        }
        footer={
          <>
            {isPublic ? null : (
              <NavLink to="/learned" className="hover:text-foreground hover:underline">
                Co se naučilo
              </NavLink>
            )}
            {isPublic ? null : <span aria-hidden="true"> · </span>}
            <NavLink to="/data" className="hover:text-foreground hover:underline">
              Mapová data
            </NavLink>
          </>
        }
      >
        <Outlet />
      </AppShell>
      <Toaster position="bottom-right" richColors theme={resolvedTheme} />
    </>
  )
}

export default Layout
