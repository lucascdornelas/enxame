"use client";

import { useState, type FormEvent } from "react";
import { Plus, Search, Trash2, Edit3, ShieldAlert } from "lucide-react";

import { ConfirmButton } from "@/components/confirm-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import {
  api,
  type ContactMemory,
  type ContactMemoryCategory,
} from "@/lib/api";
import {
  CATEGORY_LABEL_KEYS,
  CONTACT_CATEGORIES,
  categoryBadgeClass,
  filterMemoriesByCategory,
} from "@/lib/contacts";

export function ContactMemoriesManager({
  initialContactId = "",
  initialMemories = [],
}: {
  initialContactId?: string;
  initialMemories?: ContactMemory[];
}) {
  const { t } = useI18n();

  const [contactIdInput, setContactIdInput] = useState(initialContactId);
  const [activeContactId, setActiveContactId] = useState(initialContactId);
  const [categoryFilter, setCategoryFilter] = useState<ContactMemoryCategory | "all">("all");

  const [memories, setMemories] = useState<ContactMemory[]>(initialMemories);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Add Dialog state
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [newFact, setNewFact] = useState("");
  const [newCategory, setNewCategory] = useState<ContactMemoryCategory>("preference");
  const [addSaving, setAddSaving] = useState(false);

  // Edit Dialog state
  const [editingMemory, setEditingMemory] = useState<ContactMemory | null>(null);
  const [editFact, setEditFact] = useState("");
  const [editCategory, setEditCategory] = useState<ContactMemoryCategory>("preference");
  const [editSaving, setEditSaving] = useState(false);

  const handleSearch = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = contactIdInput.trim();
    if (!trimmed) return;
    setActiveContactId(trimmed);
    setSuccessMessage(null);
    setLoading(true);
    setError(null);
    api.listContactMemories(trimmed)
      .then((items) => setMemories(items))
      .catch((err) => {
        setError(err instanceof Error ? err.message : String(err));
        setMemories([]);
      })
      .finally(() => setLoading(false));
  };

  const handleCreateMemory = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeContactId || !newFact.trim()) return;
    setAddSaving(true);
    setError(null);
    try {
      const created = await api.createContactMemory(activeContactId, {
        fact: newFact.trim(),
        category: newCategory,
      });
      setMemories((prev) => [created, ...prev]);
      setIsAddOpen(false);
      setNewFact("");
      setNewCategory("preference");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAddSaving(false);
    }
  };

  const handleUpdateMemory = async (e: FormEvent) => {
    e.preventDefault();
    if (!activeContactId || !editingMemory || !editFact.trim()) return;
    setEditSaving(true);
    setError(null);
    try {
      const updated = await api.updateContactMemory(activeContactId, editingMemory.id, {
        fact: editFact.trim(),
        category: editCategory,
      });
      setMemories((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setEditingMemory(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setEditSaving(false);
    }
  };

  const handleDeleteMemory = async (memoryId: string) => {
    if (!activeContactId) return;
    try {
      await api.deleteContactMemory(activeContactId, memoryId);
      setMemories((prev) => prev.filter((m) => m.id !== memoryId));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handlePurgeLgpd = async () => {
    if (!activeContactId) return;
    setError(null);
    try {
      const result = await api.purgeContactMemories(activeContactId);
      setMemories([]);
      setSuccessMessage(
        t("contacts.purgeSuccess", {
          contact: activeContactId,
          count: result.purged_count,
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const filteredMemories = filterMemoriesByCategory(memories, categoryFilter);

  return (
    <div className="space-y-6">
      {/* Search Bar */}
      <form onSubmit={handleSearch} className="flex gap-2">
        <div className="relative flex-1">
          <Input
            value={contactIdInput}
            onChange={(e) => setContactIdInput(e.target.value)}
            placeholder={t("contacts.searchPlaceholder")}
            className="pr-10"
          />
        </div>
        <Button type="submit" disabled={loading || !contactIdInput.trim()}>
          <Search className="mr-2 h-4 w-4" />
          {t("contacts.searchButton")}
        </Button>
      </form>

      {error && (
        <div className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      {successMessage && (
        <div className="rounded-md border border-green-500/40 bg-green-500/10 p-3 text-sm text-green-700 dark:text-green-300">
          {successMessage}
        </div>
      )}

      {!activeContactId ? (
        <Card className="border-dashed">
          <CardContent className="py-12 text-center text-sm text-muted-foreground">
            {t("contacts.selectContactPrompt")}
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {/* Header Controls for Contact */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-4">
            <div className="flex items-center gap-3">
              <h2 className="text-lg font-medium tracking-tight">
                <span className="font-mono text-muted-foreground mr-1">#</span>
                {activeContactId}
              </h2>
              <Badge variant="secondary" className="font-mono text-xs">
                {t("contacts.memoriesCount", { count: memories.length })}
              </Badge>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsAddOpen(true)}
              >
                <Plus className="mr-1 h-3.5 w-3.5" />
                {t("contacts.addMemory")}
              </Button>

              <ConfirmButton
                question={t("contacts.purgeConfirmQuestion", { contact: activeContactId })}
                confirmLabel={t("contacts.purgeConfirmButton")}
                onConfirm={handlePurgeLgpd}
                variant="destructive"
                disabled={memories.length === 0}
              >
                <ShieldAlert className="mr-1.5 h-3.5 w-3.5" />
                {t("contacts.purgeLgpd")}
              </ConfirmButton>
            </div>
          </div>

          {/* Category Filter */}
          {memories.length > 0 && (
            <div className="flex items-center gap-2">
              <span className="text-xs text-muted-foreground">{t("contacts.category")}:</span>
              <div className="flex flex-wrap gap-1">
                <Button
                  size="sm"
                  variant={categoryFilter === "all" ? "secondary" : "ghost"}
                  className="h-7 text-xs"
                  onClick={() => setCategoryFilter("all")}
                >
                  {t("contacts.filterCategory")}
                </Button>
                {CONTACT_CATEGORIES.map((cat) => (
                  <Button
                    key={cat}
                    size="sm"
                    variant={categoryFilter === cat ? "secondary" : "ghost"}
                    className="h-7 text-xs"
                    onClick={() => setCategoryFilter(cat)}
                  >
                    {t(CATEGORY_LABEL_KEYS[cat])}
                  </Button>
                ))}
              </div>
            </div>
          )}

          {/* Memories List */}
          {loading ? (
            <div className="py-8 text-center text-sm text-muted-foreground">
              {t("contacts.saving")}
            </div>
          ) : filteredMemories.length === 0 ? (
            <Card className="border-dashed">
              <CardContent className="py-10 text-center text-sm text-muted-foreground">
                {t("contacts.emptyMemories")}
              </CardContent>
            </Card>
          ) : (
            <div className="grid gap-3">
              {filteredMemories.map((mem) => (
                <Card key={mem.id} className="relative overflow-hidden">
                  <CardHeader className="py-3 px-4 pb-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Badge
                          variant="outline"
                          className={`text-xs font-normal ${categoryBadgeClass(mem.category)}`}
                        >
                          {t(CATEGORY_LABEL_KEYS[mem.category])}
                        </Badge>
                        <span className="text-[11px] text-muted-foreground">
                          {t("contacts.created")}: {new Date(mem.created_at).toLocaleString()}
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
                          onClick={() => {
                            setEditingMemory(mem);
                            setEditFact(mem.fact);
                            setEditCategory(mem.category);
                          }}
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                          <span className="sr-only">{t("contacts.editMemory")}</span>
                        </Button>
                        <ConfirmButton
                          question={t("contacts.deleteMemoryConfirm")}
                          confirmLabel={t("contacts.deleteMemory")}
                          onConfirm={() => handleDeleteMemory(mem.id)}
                          variant="outline"
                        >
                          <Trash2 className="h-3.5 w-3.5 text-destructive" />
                          <span className="sr-only">{t("contacts.deleteMemory")}</span>
                        </ConfirmButton>
                      </div>
                    </div>
                  </CardHeader>
                  <CardContent className="px-4 pb-3 pt-0">
                    <p className="text-sm leading-relaxed whitespace-pre-wrap">{mem.fact}</p>
                    {mem.source_run_id && (
                      <p className="mt-2 text-[11px] text-muted-foreground">
                        {t("contacts.sourceRun")}:{" "}
                        <span className="font-mono">{mem.source_run_id}</span>
                      </p>
                    )}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Add Memory Dialog */}
      <Dialog open={isAddOpen} onOpenChange={setIsAddOpen}>
        <DialogContent>
          <form onSubmit={handleCreateMemory}>
            <DialogHeader>
              <DialogTitle>{t("contacts.addMemory")}</DialogTitle>
              <DialogDescription>
                <span className="font-mono">{activeContactId}</span>
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <Label htmlFor="add-category">{t("contacts.category")}</Label>
                <Select
                  value={newCategory}
                  onValueChange={(val) => setNewCategory(val as ContactMemoryCategory)}
                >
                  <SelectTrigger id="add-category">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CONTACT_CATEGORIES.map((cat) => (
                      <SelectItem key={cat} value={cat}>
                        {t(CATEGORY_LABEL_KEYS[cat])}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <Label htmlFor="add-fact">{t("contacts.fact")}</Label>
                <Textarea
                  id="add-fact"
                  rows={4}
                  value={newFact}
                  onChange={(e) => setNewFact(e.target.value)}
                  placeholder={t("contacts.factPlaceholder")}
                  required
                />
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsAddOpen(false)}
                disabled={addSaving}
              >
                {t("contacts.cancel")}
              </Button>
              <Button type="submit" disabled={addSaving || !newFact.trim()}>
                {addSaving ? t("contacts.saving") : t("contacts.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Edit Memory Dialog */}
      <Dialog
        open={Boolean(editingMemory)}
        onOpenChange={(open) => {
          if (!open) setEditingMemory(null);
        }}
      >
        <DialogContent>
          <form onSubmit={handleUpdateMemory}>
            <DialogHeader>
              <DialogTitle>{t("contacts.editMemory")}</DialogTitle>
              <DialogDescription>
                <span className="font-mono">{activeContactId}</span>
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <Label htmlFor="edit-category">{t("contacts.category")}</Label>
                <Select
                  value={editCategory}
                  onValueChange={(val) => setEditCategory(val as ContactMemoryCategory)}
                >
                  <SelectTrigger id="edit-category">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CONTACT_CATEGORIES.map((cat) => (
                      <SelectItem key={cat} value={cat}>
                        {t(CATEGORY_LABEL_KEYS[cat])}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <Label htmlFor="edit-fact">{t("contacts.fact")}</Label>
                <Textarea
                  id="edit-fact"
                  rows={4}
                  value={editFact}
                  onChange={(e) => setEditFact(e.target.value)}
                  placeholder={t("contacts.factPlaceholder")}
                  required
                />
              </div>
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setEditingMemory(null)}
                disabled={editSaving}
              >
                {t("contacts.cancel")}
              </Button>
              <Button type="submit" disabled={editSaving || !editFact.trim()}>
                {editSaving ? t("contacts.saving") : t("contacts.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
