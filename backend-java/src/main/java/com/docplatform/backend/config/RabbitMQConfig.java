package com.docplatform.backend.config;

import org.springframework.amqp.core.Queue;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

@Configuration
public class RabbitMQConfig {

    public static final String DOC_QUEUE = "doc_queue";

    @Bean
    public Queue docQueue() {
        return new Queue(DOC_QUEUE, true);
    }
}
