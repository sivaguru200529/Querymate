"use client";

import { Moon, Sun } from "lucide-react";

import { useTheme } from "@/components/layout/theme-provider";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";

export function ThemeSettingsCard() {
  const { theme, setTheme } = useTheme();

  return (
    <Card>
      <CardHeader>
        <CardTitle>Appearance</CardTitle>
        <CardDescription>
          Choose the interface color theme. Your preference is saved locally in
          this browser.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap items-center gap-2.5">
        <Button
          variant={theme === "dark" ? "primary" : "secondary"}
          aria-pressed={theme === "dark"}
          onClick={() => setTheme("dark")}
        >
          <Moon className="h-4 w-4" aria-hidden="true" />
          Dark
        </Button>
        <Button
          variant={theme === "light" ? "primary" : "secondary"}
          aria-pressed={theme === "light"}
          onClick={() => setTheme("light")}
        >
          <Sun className="h-4 w-4" aria-hidden="true" />
          Light
        </Button>
      </CardContent>
    </Card>
  );
}
