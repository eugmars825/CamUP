import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import type { GlassMaterial } from "../types";
import { IconCheck, IconChevronDown, IconLayers } from "./Icons";

export interface MaterialMenuProps {
  value: GlassMaterial;
  onChange: (next: GlassMaterial) => void;
  placement?: "up" | "down" | "right";
  compact?: boolean;
  id?: string;
}

interface MaterialOption {
  value: GlassMaterial;
  label: string;
  desc: string;
}

const MATERIAL_OPTIONS: MaterialOption[] = [
  { value: "mica", label: "Mica", desc: "Subtle desktop tint" },
  { value: "mica_alt", label: "Mica Alt", desc: "Deep tabbed backdrop" },
  { value: "acrylic", label: "Acrylic", desc: "Frosted translucent blur" },
  { value: "solid", label: "Solid", desc: "Opaque studio surface" },
];

export function MaterialMenu({
  value,
  onChange,
  placement = "up",
  compact = false,
  id,
}: MaterialMenuProps) {
  const [open, setOpen] = useState(false);
  const selectedIndex = Math.max(
    0,
    MATERIAL_OPTIONS.findIndex((option) => option.value === value)
  );
  const [activeIndex, setActiveIndex] = useState(selectedIndex);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const reactId = useId();
  const listboxId = `${id || reactId}-listbox`;

  const currentOption = MATERIAL_OPTIONS[selectedIndex] || MATERIAL_OPTIONS[0];

  const closeMenu = useCallback((restoreFocus: boolean) => {
    setOpen(false);
    if (restoreFocus) {
      triggerRef.current?.focus();
    }
  }, []);

  const openMenuAt = useCallback((index: number) => {
    const clamped = Math.max(0, Math.min(MATERIAL_OPTIONS.length - 1, index));
    setActiveIndex(clamped);
    setOpen(true);
  }, []);

  useEffect(() => {
    if (!open) {
      setActiveIndex(selectedIndex);
      return;
    }
    const frame = window.requestAnimationFrame(() => {
      optionRefs.current[activeIndex]?.focus();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [open, activeIndex, selectedIndex]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (ev: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(ev.target as Node)) {
        closeMenu(false);
      }
    };
    window.addEventListener("pointerdown", onPointerDown);
    return () => window.removeEventListener("pointerdown", onPointerDown);
  }, [open, closeMenu]);

  const handleSelect = (next: GlassMaterial) => {
    onChange(next);
    closeMenu(true);
  };

  const handleTriggerKeyDown = (ev: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (open) {
        setActiveIndex((selectedIndex + 1) % MATERIAL_OPTIONS.length);
      } else {
        openMenuAt(selectedIndex);
      }
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (open) {
        setActiveIndex((selectedIndex - 1 + MATERIAL_OPTIONS.length) % MATERIAL_OPTIONS.length);
      } else {
        openMenuAt(selectedIndex);
      }
    } else if (ev.key === "Home") {
      ev.preventDefault();
      openMenuAt(0);
    } else if (ev.key === "End") {
      ev.preventDefault();
      openMenuAt(MATERIAL_OPTIONS.length - 1);
    } else if (ev.key === "Escape" && open) {
      ev.preventDefault();
      ev.stopPropagation();
      closeMenu(true);
    }
  };

  const handleMenuKeyDown = (ev: ReactKeyboardEvent<HTMLDivElement>) => {
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      setActiveIndex((prev) => (prev + 1) % MATERIAL_OPTIONS.length);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      setActiveIndex((prev) => (prev - 1 + MATERIAL_OPTIONS.length) % MATERIAL_OPTIONS.length);
    } else if (ev.key === "Home") {
      ev.preventDefault();
      setActiveIndex(0);
    } else if (ev.key === "End") {
      ev.preventDefault();
      setActiveIndex(MATERIAL_OPTIONS.length - 1);
    } else if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      const chosen = MATERIAL_OPTIONS[activeIndex];
      if (chosen) handleSelect(chosen.value);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      closeMenu(true);
    } else if (ev.key === "Tab") {
      closeMenu(false);
    }
  };

  return (
    <div
      ref={containerRef}
      className={`material-menu${compact ? " compact" : ""}${open ? " open" : ""}`}
    >
      <button
        ref={triggerRef}
        id={id}
        type="button"
        className={`material-trigger${compact ? " compact" : ""}${open ? " open" : ""}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listboxId}
        aria-label="Surface material"
        title={compact ? `Surface material: ${currentOption.label}` : undefined}
        onClick={() => (open ? closeMenu(false) : openMenuAt(selectedIndex))}
        onKeyDown={handleTriggerKeyDown}
      >
        <IconLayers className="icon material-trigger-icon" />
        {compact ? null : <span className="material-trigger-label">{currentOption.label}</span>}
        <IconChevronDown className="icon material-chevron" />
      </button>

      <div
        id={listboxId}
        role="listbox"
        aria-label="Glass material options"
        aria-hidden={!open}
        className={`material-popover placement-${placement}${open ? " open" : ""}`}
        onKeyDown={handleMenuKeyDown}
      >
        {MATERIAL_OPTIONS.map((option, index) => {
          const selected = option.value === value;
          const active = index === activeIndex;
          return (
            <button
              key={option.value}
              ref={(el) => {
                optionRefs.current[index] = el;
              }}
              type="button"
              role="option"
              aria-selected={selected}
              tabIndex={open && active ? 0 : -1}
              className={`material-option${selected ? " selected" : ""}${active ? " active" : ""}`}
              onPointerEnter={() => setActiveIndex(index)}
              onClick={() => handleSelect(option.value)}
            >
              <span className="material-option-copy">
                <span className="material-option-label">{option.label}</span>
                <span className="material-option-desc">{option.desc}</span>
              </span>
              {selected ? <IconCheck className="icon material-option-check" /> : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}
