import { bindings, defineConfig, exports } from "cf/config";

export default defineConfig({
	worker: {
		name: "ghostline",
		compatibilityDate: "2026-09-01",
		entrypoint: "src/index.ts",
		observability: { enabled: true },
		domains: ["ghostline.saqoo.sh"],
		env: {
			// Pages and data both live in R2 under dvr/<name>/ (the prefix they had on vdgs.saqoo.sh, in the
			// same bucket), so publishing a viewer is an upload and never a redeploy of this Worker.
			BUCKET: bindings.r2({ name: "vdgs" }),
			// the live relay: one object per race day (src/room.ts)
			ROOM: bindings.durableObject({ worker: "ghostline", exportName: "LiveRoom" }),
			// the venue's sender writes with this key; the value stays on the deployed Worker (.dev.vars locally)
			RELAY_KEY: bindings.secret(),
		},
		exports: {
			LiveRoom: exports.durableObject({ storage: "sqlite" }),
		},
	},
});
