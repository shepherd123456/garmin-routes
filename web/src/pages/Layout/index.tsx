import { Compass, Map as MapIcon, Moon, Sun, Upload } from "lucide-react"
import { NavLink, Outlet } from "react-router"
import { Button, Toaster, cn } from "@ui"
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
    { to: "/routes", label: "Moje trasy", icon: MapIcon, show: !isPublic },
    { to: "/upload", label: "Nahrát běh", icon: Upload, show: !isPublic },
  ]

  return (
    <>
      <AppShell
        brand={{ label: "garmin-routes" }}
        items={items}
        actions={
          <>
            {isPublic ? null : (
              <NavLink
                to="/guide"
                aria-label="Jak to funguje"
                title="Jak to funguje"
                className={({ isActive }) =>
                  cn(
                    "inline-flex size-9 items-center justify-center rounded-full border text-base font-bold transition-colors",
                    isActive
                      ? "border-primary bg-primary text-primary-foreground"
                      : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
                  )
                }
              >
                <span aria-hidden="true">?</span>
              </NavLink>
            )}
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
            {isPublic ? null : (
              <>
                <span aria-hidden="true"> · </span>
                <NavLink to="/guide" className="hover:text-foreground hover:underline">
                  Jak to funguje
                </NavLink>
              </>
            )}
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
