const { withGradleProperties } = require('expo/config-plugins');

// EAS free builders have 16 GB. Compile Kotlin inside the Gradle JVM
// instead of spawning a second Kotlin daemon that holds its own heap.
module.exports = function withKotlinInProcess(config) {
  return withGradleProperties(config, (cfg) => {
    const key = 'kotlin.compiler.execution.strategy';
    cfg.modResults = cfg.modResults.filter((p) => !(p.type === 'property' && p.key === key));
    cfg.modResults.push({ type: 'property', key, value: 'in-process' });
    return cfg;
  });
};
