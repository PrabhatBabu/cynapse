package com.docplatform.backend.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.amqp.AmqpConnectException;
import org.springframework.amqp.core.AmqpAdmin;
import org.springframework.amqp.core.Binding;
import org.springframework.amqp.core.BindingBuilder;
import org.springframework.amqp.core.DirectExchange;
import org.springframework.amqp.core.Queue;
import org.springframework.amqp.core.QueueBuilder;
import org.springframework.amqp.rabbit.core.RabbitTemplate;
import org.springframework.boot.ApplicationRunner;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/**
 * The queues are declared only here. The worker checks they exist but doesn't
 * declare them, because RabbitMQ rejects a second declaration with different
 * settings.
 */
@Configuration
public class RabbitMQConfig {

    private static final Logger log = LoggerFactory.getLogger(RabbitMQConfig.class);

    public static final String DOC_QUEUE = "doc_queue";
    public static final String DEAD_LETTER_EXCHANGE = "doc_queue.dlx";
    public static final String DEAD_LETTER_QUEUE = "doc_queue.dlq";

    // Redeliveries before RabbitMQ moves a message to the dead letter queue.
    // Above the worker's own limit of 5 attempts, so normal retries never reach it.
    public static final int DELIVERY_LIMIT = 10;

    // Quorum queue: RabbitMQ counts every redelivery, including ones caused by a
    // worker crashing mid-document, which the worker itself can't count.
    @Bean
    public Queue docQueue() {
        return QueueBuilder.durable(DOC_QUEUE)
                .quorum()
                .deliveryLimit(DELIVERY_LIMIT)
                .deadLetterExchange(DEAD_LETTER_EXCHANGE)
                .deadLetterRoutingKey(DEAD_LETTER_QUEUE)
                .build();
    }

    // Nothing consumes this: messages stay here for a person to inspect, and
    // the "Dead letter queue not empty" alert fires while it holds any.
    @Bean
    public Queue deadLetterQueue() {
        return QueueBuilder.durable(DEAD_LETTER_QUEUE).build();
    }

    @Bean
    public DirectExchange deadLetterExchange() {
        return new DirectExchange(DEAD_LETTER_EXCHANGE);
    }

    @Bean
    public Binding deadLetterBinding() {
        return BindingBuilder.bind(deadLetterQueue()).to(deadLetterExchange()).with(DEAD_LETTER_QUEUE);
    }

    // Spring declares queues only when it first connects, which would otherwise
    // be the first upload. Do it at startup so the worker finds them right away.
    @Bean
    public ApplicationRunner declareQueues(AmqpAdmin amqpAdmin, RabbitTemplate rabbitTemplate) {
        return args -> {
            try {
                amqpAdmin.initialize();
                // initialize() only logs a failed declaration, so declare the main
                // queue once more directly to find out whether it worked
                Queue queue = docQueue();
                rabbitTemplate.execute(channel -> channel.queueDeclare(queue.getName(), queue.isDurable(),
                        queue.isExclusive(), queue.isAutoDelete(), queue.getArguments()));
                log.info("RabbitMQ queues ready: {} (quorum, delivery limit {}) and {}",
                        DOC_QUEUE, DELIVERY_LIMIT, DEAD_LETTER_QUEUE);
            } catch (AmqpConnectException e) {
                log.warn("RabbitMQ is not reachable yet; the queues will be declared once it connects");
            } catch (RuntimeException e) {
                log.error("Could not declare the RabbitMQ queues. If doc_queue exists from an older "
                        + "version as a classic queue, delete it in the RabbitMQ console and restart. Cause: {}",
                        e.getMessage());
            }
        };
    }
}
