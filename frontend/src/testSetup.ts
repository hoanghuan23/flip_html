import { beforeEach } from "vitest";
import config from "../../config/style_config.json";
import { applyStyleConfig, type StyleConfig } from "./styleConfig";
beforeEach(() => applyStyleConfig(config as StyleConfig));
