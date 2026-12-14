import { Compass, Map as MapIcon, Moon, Route as RouteIcon, Sun, Upload } from "lucide-react"
import { NavLink, Outlet } from "react-router"
import { Button } from "@/components/ui/button"
import { Toaster } from "@/components/ui/sonner"
import { usePublicMode } from "@/lib/queries"
import { cn } from "@/lib/utils"
import { useThemeSync } from "./hooks/useThemeSync"

function navLinkClass({ isActive }: { isActive: boolean }) {
  return cn(
    "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
    isActive
      ? "bg-accent text-accent-foreground"
      : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
  )
}

export function Layout() {
  const { resolvedTheme, toggleTheme } = useThemeSync()
  const isPublic = usePublicMode()

  return (
    <div className="min-h-screen flex flex-col bg-background text-foreground">
      <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/75">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
          <div className="flex items-center gap-4 sm:gap-6">
            <NavLink
              to="/"
              className="flex items-center gap-2 font-semibold tracking-tight text-foreground"
            >
              <RouteIcon className="size-5 text-primary" aria-hidden="true" />
              <span>garmin-routes</span>
            </NavLink>

            <nav
              aria-label="Primary"
              className="-mx-1 flex items-center gap-1 overflow-x-auto px-1"
            >
              <NavLink to="/" end className={navLinkClass}>
                <Compass className="size-4" aria-hidden="true" />
                <span>Generovat</span>
              </NavLink>
              {isPublic ? null : (
                <>
                  <NavLink to="/routes" className={navLinkClass}>
                    <MapIcon className="size-4" aria-hidden="true" />
                    <span>Moje trasy</span>
                  </NavLink>
                  <NavLink to="/upload" className={navLinkClass}>
                    <Upload className="size-4" aria-hidden="true" />
                    <span>Nahrát běh</span>
                  </NavLink>
                </>
              )}
            </nav>
          </div>

          <div className="flex items-center gap-1">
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
              aria-label={resolvedTheme === "dark" ? "Přepnout na světlý režim" : "Přepnout na tmavý režim"}
              title={resolvedTheme === "dark" ? "Přepnout na světlý režim" : "Přepnout na tmavý režim"}
            >
              {resolvedTheme === "dark" ? (
                <Sun className="size-4" aria-hidden="true" />
              ) : (
                <Moon className="size-4" aria-hidden="true" />
              )}
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        <Outlet />
      </main>

      <footer className="border-t py-3 text-center text-xs text-muted-foreground">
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
      </footer>

      <Toaster position="bottom-right" richColors theme={resolvedTheme} />
    </div>
  )
}

export default Layout
