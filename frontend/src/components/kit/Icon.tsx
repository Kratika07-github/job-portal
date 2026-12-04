import {
  Activity, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Bell, Bookmark, Briefcase, BriefcaseBusiness, Building2, ChartNoAxesColumnIncreasing, Check,
  ChevronDown, ChevronLeft, ChevronRight, CircleCheck, CircleHelp, ClipboardList, Clock, Copy, Database, Download,
  ExternalLink, FileText, Globe, Info, LayoutDashboard, LayoutGrid, Layers, List, LockKeyhole, LogOut, Mail, MapPin, Menu,
  Phone, Plus, RefreshCw, Search, Shield, SlidersHorizontal, Sparkles, Target, TrendingUp, TriangleAlert, User, Users, X,
  Zap, type LucideIcon,
} from "lucide-react";

/**
 * Every interface icon comes from lucide-react, through this one map. Pages keep using <Icon name="..."/>,
 * so swapping an icon is a one-line change here. Decorative by default; pass `label` for a meaningful icon.
 */
const ICONS = {
  dashboard: LayoutDashboard,
  briefcase: BriefcaseBusiness,
  briefcaseClassic: Briefcase,
  building: Building2,
  trend: TrendingUp,
  chart: ChartNoAxesColumnIncreasing,
  database: Database,
  users: Users,
  report: FileText,
  search: Search,
  bell: Bell,
  logout: LogOut,
  menu: Menu,
  close: X,
  chevronDown: ChevronDown,
  chevronLeft: ChevronLeft,
  chevronRight: ChevronRight,
  external: ExternalLink,
  mail: Mail,
  phone: Phone,
  user: User,
  bookmark: Bookmark,
  filter: SlidersHorizontal,
  grid: LayoutGrid,
  list: List,
  refresh: RefreshCw,
  check: Check,
  alert: TriangleAlert,
  info: Info,
  globe: Globe,
  pin: MapPin,
  clock: Clock,
  copy: Copy,
  shield: Shield,
  spark: Sparkles,
  target: Target,
  download: Download,
  plus: Plus,
  arrowLeft: ArrowLeft,
  arrowRight: ArrowRight,
  arrowUp: ArrowUp,
  arrowDown: ArrowDown,
  layers: Layers,
  activity: Activity,
  zap: Zap,
  circleCheck: CircleCheck,
  circleHelp: CircleHelp,
  lock: LockKeyhole,
  clipboard: ClipboardList,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICONS;

export default function Icon({ name, size = 18, className = "", strokeWidth = 1.9, label }: {
  name: IconName; size?: number; className?: string; strokeWidth?: number; label?: string;
}) {
  const Svg = ICONS[name];
  return (
    <Svg
      size={size}
      strokeWidth={strokeWidth}
      className={`shrink-0 ${className}`}
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    />
  );
}
