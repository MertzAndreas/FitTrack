import { Check, Pencil, X } from "lucide-react";
import { useState } from "react";
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
  DrawerTrigger,
} from "@/components/ui/drawer";
import { Button } from "@/components/ui/button";
import { CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { calculateItemMacros, getServingInfo, type Food } from "../food";
import { ImageBox } from "../ImageBox";
import { MacroTiles } from "./MacroTiles";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import z from "zod";
import {
  Field,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@/components/ui/field";

type Unit = "g" | "serving";

type FoodDetailsCardProps = {
  food: Food;
  initialGrams?: number;
  mealCount: number;
  isSubmitting: boolean;
  onConfirm: (quantity: number, submit: boolean) => void;
  onCancel: () => void;
};

const round = (value: number) => Math.round(value * 100) / 100;

export const FoodDetailsCard = ({
  food,
  initialGrams,
  mealCount,
  isSubmitting,
  onConfirm,
  onCancel,
}: FoodDetailsCardProps) => {
  const serving = getServingInfo(food);
  const isEditing = initialGrams !== undefined;
  const [unit, setUnit] = useState<Unit>(
    isEditing ? "g" : serving ? "serving" : "g",
  );
  const [amountInput, setAmountInput] = useState<string>(() =>
    String(isEditing ? initialGrams : serving ? 1 : 100),
  );

  const parsed = Number(amountInput);
  const amount = Number.isFinite(parsed) ? parsed : 0;
  const grams = Math.max(
    0,
    unit === "serving" && serving ? amount * serving.grams : amount,
  );
  const isValid = grams >= 0.1;

  const changeUnit = (next: Unit) => {
    if (next === unit) return;
    if (serving && isValid) {
      setAmountInput(
        String(round(next === "serving" ? grams / serving.grams : grams)),
      );
    }
    setUnit(next);
  };

  const hint =
    serving && isValid
      ? unit === "serving"
        ? `${round(grams / serving.grams)} × ${serving.label} = ${round(grams)} g`
        : `= ${round(grams / serving.grams)} servings`
      : null;

  const subtitle = [food.brands, serving && `Serving: ${serving.label}`]
    .filter(Boolean)
    .join(" · ");

  return (
    <>
      <CardHeader className="grid-cols-[auto_auto_1fr] items-center gap-4">
        <ImageBox className="size-24" img={food.img} alt={food.name} />
        <div className="space-y-1">
          <span className="text-xs uppercase tracking-widest text-muted-foreground">
            Select amount of
          </span>
          <CardTitle className="truncate text-xl normal-case tracking-normal">
            {food.name}
          </CardTitle>
          {subtitle && (
            <p className="truncate text-sm text-muted-foreground">{subtitle}</p>
          )}
        </div>

        <Drawer showSwipeHandle>
          <DrawerTrigger
            render={
              <Button
                variant="secondary"
                className={"size-24 justify-self-end"}
              >
                <Pencil className="size-6" />
              </Button>
            }
          />
          <DrawerContent className={"h-screen"}>
            <DrawerHeader>
              <DrawerTitle>
                {true ? `Update ${food.name}` : "Create"}
              </DrawerTitle>
            </DrawerHeader>
            <div className="mx-auto min-h-0 w-full max-w-6xl flex-1 overflow-y-auto ">
              <FoodMacroForm food={food} />
            </div>
          </DrawerContent>
        </Drawer>
      </CardHeader>
      <CardContent className="space-y-6">
        <MacroTiles macros={calculateItemMacros({ food, quantity: grams })} />
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-4">
            <Label htmlFor="select-amount">Amount</Label>
            {serving && (
              <ToggleGroup
                variant="outline"
                spacing={0}
                aria-label="Amount unit"
                value={[unit]}
                onValueChange={(value) => {
                  const next = value[0];
                  if (next === "g" || next === "serving") changeUnit(next);
                }}
              >
                <ToggleGroupItem value="g" className="h-8 px-3">
                  Grams
                </ToggleGroupItem>
                <ToggleGroupItem value="serving" className="h-8 px-3">
                  Servings
                </ToggleGroupItem>
              </ToggleGroup>
            )}
          </div>
          <div className="relative">
            <Input
              autoFocus
              id="select-amount"
              type="number"
              step="any"
              aria-invalid={amountInput.trim() !== "" && !isValid}
              value={amountInput}
              onChange={(e) => setAmountInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && isValid && !isSubmitting)
                  onConfirm(grams, false);
              }}
              className="h-14 pr-28 text-3xl font-semibold tabular-nums"
            />
            <span className="pointer-events-none absolute right-0 top-1/2 -translate-y-1/2 text-xs font-semibold uppercase tracking-widest">
              {unit === "g" ? "grams" : "serving"}
            </span>
          </div>
          {hint && (
            <p className="text-xs tabular-nums text-muted-foreground">{hint}</p>
          )}
        </div>
        <div className="flex flex-col gap-5">
          <div className="flex gap-3">
            <Button
              size="lg"
              className="flex-1"
              disabled={isSubmitting || !isValid}
              onClick={() => onConfirm(grams, false)}
            >
              <Check /> {isEditing ? "Save changes" : "Add to list"}
            </Button>
            <Button size="lg" variant="outline" onClick={onCancel}>
              <X />
              Cancel
            </Button>
          </div>
          {mealCount > 0 && (
            <Button
              disabled={isSubmitting || !isValid}
              onClick={() => onConfirm(grams, true)}
              size="lg"
              variant="secondary"
            >
              {isSubmitting ? "Adding…" : `Add ${mealCount} to meal`}
            </Button>
          )}
        </div>
      </CardContent>
    </>
  );
};

export const schema = z
  .object({
    code: z.string().min(1),
    kcalPer100g: z.number().positive(),
    proteinPer100g: z.number().positive(),
    fatPer100g: z.number().positive(),
    carbsPer100g: z.number().positive(),
    name: z.string().min(1),
    brand: z.optional(z.string().min(1)),
    servingSize: z.optional(z.string().min(1)),
    servingQuantity: z.optional(z.number().positive()),
  })
  .refine((d) => !!d.servingSize === !!d.servingQuantity, {
    message: "Provide both serving size and quantity or neither",
    path: ["servingQuantity"],
  });

export type FormValues = z.infer<typeof schema>;

const blankToUndefined = (v: unknown) => {
  if (v === "" || v == null) return undefined;
  if (typeof v === "string") return v;
  return v;
};

const blankToUndefinedNumber = (v: unknown) => {
  if (v === "" || v == null) return undefined;
  const n = Number(v);
  return Number.isNaN(n) ? undefined : n;
};

const FoodMacroForm = ({ food }: { food: Food }) => {
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: food.name,
      brand: food.brands,
      code: food.code,
      servingSize: food.servingSize,
      servingQuantity: food.servingQuantity,
      kcalPer100g: food.kcalPer100g,
      proteinPer100g: food.proteinPer100g,
      carbsPer100g: food.carbsPer100g,
      fatPer100g: food.fatPer100g,
    },
  });

  const onSave = (data: FormValues) => {
    console.log(data);
  };

  return (
    <>
      <form
        id="food-form"
        onSubmit={handleSubmit(onSave)}
        className="flex flex-col p-4 gap-4 md:gap-8"
      >
        <FieldGroup className="grid grid-cols-2 gap-8">
          <Field data-invalid={!!errors.code} className="col-span-2">
            <FieldLabel htmlFor="code">Barcode</FieldLabel>
            <Input
              id="code"
              aria-invalid={!!errors.code}
              {...register("code")}
            />
            <FieldError errors={[errors.code]} />
          </Field>
          <Field data-invalid={!!errors.name}>
            <FieldLabel htmlFor="name">Name</FieldLabel>
            <Input
              id="name"
              aria-invalid={!!errors.name}
              {...register("name")}
            />
            <FieldError errors={[errors.name]} />
          </Field>

          <Field data-invalid={!!errors.brand}>
            <FieldLabel htmlFor="brand">Brand</FieldLabel>
            <Input
              id="brand"
              aria-invalid={!!errors.brand}
              {...register("brand", { setValueAs: blankToUndefined })}
            />
            <FieldError errors={[errors.brand]} />
          </Field>
        </FieldGroup>

        <FieldGroup className="grid grid-cols-2 md:grid-cols-4 gap-8">
          <Field data-invalid={!!errors.kcalPer100g}>
            <FieldLabel htmlFor="kcalPer100g">Energy (kcal / 100g)</FieldLabel>
            <Input
              id="kcalPer100g"
              type="number"
              step="any"
              aria-invalid={!!errors.kcalPer100g}
              {...register("kcalPer100g", { valueAsNumber: true })}
            />
            <FieldError errors={[errors.kcalPer100g]} />
          </Field>

          <Field data-invalid={!!errors.proteinPer100g}>
            <FieldLabel htmlFor="proteinPer100g">Protein (g / 100g)</FieldLabel>
            <Input
              id="proteinPer100g"
              type="number"
              step="any"
              aria-invalid={!!errors.proteinPer100g}
              {...register("proteinPer100g", { valueAsNumber: true })}
            />
            <FieldError errors={[errors.proteinPer100g]} />
          </Field>

          <Field data-invalid={!!errors.carbsPer100g}>
            <FieldLabel htmlFor="carbsPer100g">Carbs (g / 100g)</FieldLabel>
            <Input
              id="carbsPer100g"
              type="number"
              step="any"
              aria-invalid={!!errors.carbsPer100g}
              {...register("carbsPer100g", { valueAsNumber: true })}
            />
            <FieldError errors={[errors.carbsPer100g]} />
          </Field>

          <Field data-invalid={!!errors.fatPer100g}>
            <FieldLabel htmlFor="fatPer100g">Fat (g / 100g)</FieldLabel>
            <Input
              id="fatPer100g"
              type="number"
              step="any"
              aria-invalid={!!errors.fatPer100g}
              {...register("fatPer100g", { valueAsNumber: true })}
            />
            <FieldError errors={[errors.fatPer100g]} />
          </Field>
        </FieldGroup>

        <FieldGroup className="grid grid-cols-2 gap-8">
          <Field data-invalid={!!errors.servingSize}>
            <FieldLabel htmlFor="servingSize">Serving size</FieldLabel>
            <Input
              id="servingSize"
              placeholder="e.g. 1 slice"
              aria-invalid={!!errors.servingSize}
              {...register("servingSize", { setValueAs: blankToUndefined })}
            />
            <FieldError errors={[errors.servingSize]} />
          </Field>

          <Field data-invalid={!!errors.servingQuantity}>
            <FieldLabel htmlFor="servingQuantity">
              Serving quantity (g)
            </FieldLabel>
            <Input
              id="servingQuantity"
              type="number"
              step="any"
              placeholder="g"
              aria-invalid={!!errors.servingQuantity}
              {...register("servingQuantity", {
                setValueAs: blankToUndefinedNumber,
              })}
            />
            <FieldError errors={[errors.servingQuantity]} />
          </Field>
        </FieldGroup>
      </form>
      <DrawerFooter>
        <Button type="submit" form="food-form">
          Save
        </Button>
        <DrawerClose render={<Button variant="outline" />}>Cancel</DrawerClose>
      </DrawerFooter>
    </>
  );
};
