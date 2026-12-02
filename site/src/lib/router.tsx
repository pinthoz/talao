"use client";
// The few react-router pieces the views use, on Next's router, so the views are
// the same files as in web/ (the local app) apart from this import.
import NextLink from "next/link";
import {
  useParams as useNextParams, usePathname, useRouter, useSearchParams as useNextSearchParams,
} from "next/navigation";
import { useCallback, useMemo, type AnchorHTMLAttributes, type ReactNode } from "react";

type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href"> & { to: string; children?: ReactNode };

export function Link({ to, ...rest }: LinkProps) {
  return <NextLink href={to} {...rest} />;
}

type NavLinkProps = Omit<LinkProps, "className"> & {
  end?: boolean;
  className?: string | ((state: { isActive: boolean }) => string | undefined);
};

export function NavLink({ to, end, className, ...rest }: NavLinkProps) {
  const path = usePathname() ?? "/";
  const isActive = end || to === "/" ? path === to : path === to || path.startsWith(`${to}/`);
  return (
    <NextLink href={to} aria-current={isActive ? "page" : undefined}
      className={typeof className === "function" ? className({ isActive }) : className} {...rest} />
  );
}

export function useNavigate() {
  const router = useRouter();
  return useCallback((to: string | number, options?: { replace?: boolean }) => {
    if (typeof to === "number") {
      if (to < 0) router.back(); else router.forward();
    } else if (options?.replace) router.replace(to);
    else router.push(to);
  }, [router]);
}

export function useParams(): Record<string, string | undefined> {
  const params = useNextParams() ?? {};
  const decode = (value: string) => { try { return decodeURIComponent(value); } catch { return value; } };
  return Object.fromEntries(Object.entries(params).map(([key, value]) =>
    [key, Array.isArray(value) ? value.map(decode).join("/") : decode(String(value))]));
}

type SetParams = (next: URLSearchParams | Record<string, string>, options?: { replace?: boolean }) => void;

export function useSearchParams(): [URLSearchParams, SetParams] {
  const current = useNextSearchParams();
  const router = useRouter();
  const path = usePathname() ?? "/";
  const text = current?.toString() ?? "";
  const params = useMemo(() => new URLSearchParams(text), [text]);
  const set = useCallback<SetParams>((next, options) => {
    const search = new URLSearchParams(next).toString();
    const url = search ? `${path}?${search}` : path;
    if (options?.replace) router.replace(url, { scroll: false }); else router.push(url, { scroll: false });
  }, [router, path]);
  return [params, set];
}
